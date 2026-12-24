"""Audio ingestion, windowing, acoustic features and explicit scoring adapters.

This module deliberately contains no training code and no bundled model or
threshold.  It only extracts honest, deterministic features from PCM/WAV
input.  An anomaly score is produced solely when an explicit, compatible
scoring adapter and an explicit threshold have been configured; otherwise the
result reports ``not_ready`` or ``uncalibrated`` while still exposing the
computed acoustic features.
"""
from __future__ import annotations

import json
import math
import pickle
import struct
from collections import deque
from pathlib import Path

import numpy as np

from .schema import result

FEATURE_VERSION = 'v1'
FEATURE_ORDER = 'rms+log_mel_mean+mfcc_mean'
DEFAULT_SAMPLE_RATE = 16000
DEFAULT_WINDOW_S = 1.0
DEFAULT_HOP_S = 0.5


class AudioInputError(ValueError):
    """Invalid PCM-style input, carrying a stable reason code."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _finite_float(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return value if math.isfinite(value) else None


def _validate_positive(value, name, *, allow_zero=False):
    value = _finite_float(value)
    if value is None or (value < 0 if allow_zero else value <= 0):
        raise ValueError(f'{name} must be a finite {"non-negative" if allow_zero else "positive"} number')
    return value


def _validate_int(value, name, minimum=1):
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)):
        raise ValueError(f'{name} must be an integer')
    value = int(value)
    if value < minimum:
        raise ValueError(f'{name} must be >= {minimum}')
    return value


def _to_mono(samples):
    """Return (mono float64 array, input channel count), rejecting bad input."""
    if samples is None:
        raise AudioInputError('no_audio')
    try:
        array = np.asarray(samples, dtype=np.float64)
    except (TypeError, ValueError, OverflowError) as exc:
        raise AudioInputError('not_numeric') from exc
    if array.ndim == 0:
        raise AudioInputError('invalid_shape')
    if array.ndim == 1:
        channels = 1
        mono = array
    elif array.ndim == 2:
        if array.shape[0] == 0 or array.shape[1] == 0:
            raise AudioInputError('no_audio')
        if array.shape[1] > 32:
            raise AudioInputError('too_many_channels')
        channels = int(array.shape[1])
        mono = array.mean(axis=1)
    else:
        raise AudioInputError('invalid_shape')
    if mono.size == 0:
        raise AudioInputError('no_audio')
    if not np.isfinite(mono).all():
        raise AudioInputError('non_finite_samples')
    if float(np.max(np.abs(mono))) > 1.0 + 1e-6:
        raise AudioInputError('samples_out_of_range')
    return np.ascontiguousarray(mono, dtype=np.float64), channels


def _resample(samples, source_rate, target_rate):
    """Band-limited decimation and interpolation to the working rate.

    Unity commonly delivers 48 kHz mixed audio. Decimation first applies a
    Blackman-windowed sinc low-pass with its cutoff below the new Nyquist
    frequency, so content above it cannot fold into acoustic features.
    """
    if source_rate == target_rate:
        return samples.astype(np.float64, copy=False)
    if samples.size == 0:
        return samples
    working = samples.astype(np.float64, copy=False)
    if source_rate > target_rate:
        cutoff = 0.45 * float(target_rate) / float(source_rate)
        half = 64
        offsets = np.arange(-half, half + 1, dtype=np.float64)
        kernel = 2.0 * cutoff * np.sinc(2.0 * cutoff * offsets)
        kernel *= np.blackman(kernel.size)
        kernel /= kernel.sum()
        working = np.convolve(np.pad(working, half, mode='edge'), kernel, mode='valid')
    length = max(1, int(round(working.size * target_rate / source_rate)))
    if working.size == 1:
        return np.full(length, working[0], dtype=np.float64)
    positions = np.arange(length, dtype=np.float64) * (source_rate / target_rate)
    positions = np.clip(positions, 0.0, working.size - 1)
    return np.interp(positions, np.arange(working.size, dtype=np.float64), working)


def _mel_filterbank(sample_rate, n_fft, n_mels, fmin, fmax):
    if not 0.0 <= fmin < fmax <= sample_rate / 2.0:
        raise ValueError('require 0 <= fmin < fmax <= sample_rate / 2')
    mel_min = 2595.0 * np.log10(1.0 + fmin / 700.0)
    mel_max = 2595.0 * np.log10(1.0 + fmax / 700.0)
    mel_points = np.linspace(mel_min, mel_max, n_mels + 2)
    hz_points = 700.0 * (10.0 ** (mel_points / 2595.0) - 1.0)
    bins = np.floor((n_fft + 1) * hz_points / sample_rate).astype(int)
    bins = np.clip(bins, 0, n_fft // 2)
    bank = np.zeros((n_mels, n_fft // 2 + 1), dtype=np.float64)
    for index in range(1, n_mels + 1):
        left, center, right = int(bins[index - 1]), int(bins[index]), int(bins[index + 1])
        if center <= left:
            center = left + 1
        if right <= center:
            right = center + 1
        if left < center <= n_fft // 2 + 1:
            stop = min(center, n_fft // 2 + 1)
            bank[index - 1, left:stop] = (np.arange(left, stop) - left) / (center - left)
        if center < right:
            start = max(center, 0)
            stop = min(right, n_fft // 2 + 1)
            bank[index - 1, start:stop] = (right - np.arange(start, stop)) / (right - center)
    # A degenerate filter with no FFT-bin coverage must not zero out all energy.
    if not np.any(bank):
        bank[:, 0] = 1.0
    return bank


def _dct_matrix(n_mels, n_mfcc):
    n = np.arange(n_mels, dtype=np.float64)
    k = np.arange(n_mfcc, dtype=np.float64)[:, None]
    matrix = np.cos(np.pi * k * (2.0 * n + 1.0) / (2.0 * n_mels)) * math.sqrt(2.0 / n_mels)
    matrix[0] /= math.sqrt(2.0)
    return matrix


class FeatureNormalizer:
    """Explicit, load-only feature normalizer (no fitting here)."""

    def __init__(self, mean, std, *, feature_version=FEATURE_VERSION, feature_dim=None):
        mean = np.asarray(mean, dtype=np.float64).reshape(-1)
        std = np.asarray(std, dtype=np.float64).reshape(-1)
        if mean.size == 0 or mean.shape != std.shape:
            raise ValueError('normalizer mean/std must be non-empty and same length')
        if not np.isfinite(mean).all() or not np.isfinite(std).all():
            raise ValueError('normalizer values must be finite')
        if np.any(std <= 0):
            raise ValueError('normalizer std must be positive')
        if feature_dim is not None and int(feature_dim) != mean.size:
            raise ValueError('normalizer feature_dim mismatch')
        if not isinstance(feature_version, str) or not feature_version:
            raise ValueError('normalizer feature_version must be a non-empty string')
        self.mean = mean
        self.std = std
        self.feature_dim = int(mean.size)
        self.feature_version = feature_version

    def check_compatibility(self, feature_version, feature_dim):
        if self.feature_version != feature_version:
            raise ValueError('normalizer feature_version mismatch')
        if self.feature_dim != int(feature_dim):
            raise ValueError('normalizer feature_dim mismatch')

    def transform(self, feature_vector):
        vector = np.asarray(feature_vector, dtype=np.float64).reshape(-1)
        if vector.size != self.feature_dim:
            raise ValueError('normalizer feature_dim mismatch')
        return (vector - self.mean) / self.std

    @classmethod
    def load(cls, path):
        """Load an explicit normalizer from JSON or NPZ metadata."""
        path = Path(path)
        if path.suffix.lower() == '.npz':
            with np.load(path, allow_pickle=False) as data:
                mean = data['mean']
                std = data['std']
                version = str(data['feature_version'].item()) if 'feature_version' in data else FEATURE_VERSION
                dim = int(data['feature_dim'].item()) if 'feature_dim' in data else None
            return cls(mean, std, feature_version=version, feature_dim=dim)
        with path.open(encoding='utf-8') as stream:
            obj = json.load(stream)
        if not isinstance(obj, dict):
            raise ValueError('normalizer JSON must be an object')
        return cls(obj.get('mean'), obj.get('std'),
                   feature_version=obj.get('feature_version', FEATURE_VERSION),
                   feature_dim=obj.get('feature_dim'))


class ScoringAdapter:
    """Explicit scoring interface. Higher scores mean more anomalous.

    Subclasses only implement :meth:`score`; training is intentionally absent.
    """

    name = 'custom'
    higher_is_anomalous = True

    def __init__(self, *, feature_version=FEATURE_VERSION, feature_dim=None):
        if not isinstance(feature_version, str) or not feature_version:
            raise ValueError('feature_version must be a non-empty string')
        self.feature_version = feature_version
        self.feature_dim = None if feature_dim is None else int(feature_dim)

    def check_compatibility(self, feature_version, feature_dim):
        if self.feature_version != feature_version:
            raise ValueError('adapter feature_version mismatch')
        if self.feature_dim is None or self.feature_dim != int(feature_dim):
            raise ValueError('adapter feature_dim mismatch')

    def score(self, feature_vector):
        raise NotImplementedError


class IsolationForestAdapter(ScoringAdapter):
    """Adapter for an already-fitted, explicitly supported Isolation Forest.

    The wrapped estimator must expose ``decision_function`` or ``score_samples``.
    Scores are negated so that larger values mean more anomalous.  This class
    never calls ``fit`` or mutates the estimator.
    """

    name = 'isolation_forest'

    def __init__(self, model, *, feature_version=FEATURE_VERSION, feature_dim=None):
        inferred = getattr(model, 'n_features_in_', None)
        if feature_dim is None and inferred is not None:
            feature_dim = int(inferred)
        super().__init__(feature_version=feature_version, feature_dim=feature_dim)
        if not callable(getattr(model, 'decision_function', None)) and not callable(
                getattr(model, 'score_samples', None)):
            raise ValueError('model must expose decision_function or score_samples')
        if inferred is not None and self.feature_dim is not None and int(inferred) != self.feature_dim:
            raise ValueError('model feature dimension mismatch')
        self.model = model

    def score(self, feature_vector):
        vector = np.asarray(feature_vector, dtype=np.float64).reshape(1, -1)
        if self.feature_dim is not None and vector.shape[1] != self.feature_dim:
            raise ValueError('feature dimension mismatch')
        function = getattr(self.model, 'decision_function', None)
        if not callable(function):
            function = self.model.score_samples
        raw = np.asarray(function(vector), dtype=np.float64).reshape(-1)
        if raw.size != 1 or not math.isfinite(float(raw[0])):
            raise ValueError('model returned an invalid score')
        return -float(raw[0])

    @classmethod
    def load(cls, path, *, feature_version=FEATURE_VERSION, feature_dim=None):
        path = Path(path)
        if path.suffix.lower() in ('.joblib', '.jl'):
            try:
                import joblib  # type: ignore
            except ImportError as exc:
                raise ValueError('joblib is required to load this model') from exc
            model = joblib.load(path)
        else:
            with path.open('rb') as stream:
                model = pickle.load(stream)
        return cls(model, feature_version=feature_version, feature_dim=feature_dim)


def _read_wav(path):
    """Read PCM or IEEE-float WAV into mono float64 using stdlib + numpy."""
    raw = Path(path).read_bytes()
    if len(raw) < 12 or raw[:4] != b'RIFF' or raw[8:12] != b'WAVE':
        raise ValueError('not a RIFF/WAVE file')
    fmt = None
    chunks = []
    offset = 12
    while offset + 8 <= len(raw):
        chunk_id = raw[offset:offset + 4]
        size = struct.unpack_from('<I', raw, offset + 4)[0]
        start = offset + 8
        end = start + size
        if end > len(raw):
            raise ValueError('truncated WAV chunk')
        payload = raw[start:end]
        if chunk_id == b'fmt ':
            fmt = payload
        elif chunk_id == b'data':
            chunks.append(payload)
        offset = end + (size & 1)
    if fmt is None or len(fmt) < 16 or not chunks:
        raise ValueError('WAV missing fmt or data chunk')
    audio_format, channels, rate, _, block_align, bits = struct.unpack_from('<HHIIHH', fmt, 0)
    if audio_format == 0xFFFE:
        if len(fmt) < 40:
            raise ValueError('truncated WAVE_FORMAT_EXTENSIBLE header')
        valid_bits = struct.unpack_from('<H', fmt, 18)[0]
        audio_format = struct.unpack_from('<H', fmt, 24)[0]
        if valid_bits not in (0, bits):
            raise ValueError('padded WAV sample containers are not supported')
    if channels < 1 or channels > 32 or rate < 1 or rate > 1_000_000:
        raise ValueError('unsupported WAV channel count or rate')
    if block_align != channels * ((bits + 7) // 8):
        raise ValueError('padded or invalid WAV block alignment is not supported')
    data = b''.join(chunks)
    width = (bits + 7) // 8
    frame_bytes = width * channels
    if width == 0 or frame_bytes == 0:
        raise ValueError('unsupported WAV sample width')
    if len(data) % frame_bytes:
        raise ValueError('WAV data is not frame aligned')
    count = len(data) // frame_bytes
    if count == 0:
        return np.zeros(0, dtype=np.float64), rate, channels
    if audio_format == 1:
        if bits == 8:
            values = np.frombuffer(data, dtype=np.uint8).astype(np.float64)
            values = (values - 128.0) / 128.0
        elif bits == 16:
            values = np.frombuffer(data, dtype='<i2').astype(np.float64) / 32768.0
        elif bits == 24:
            bytes_view = np.frombuffer(data, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
            signed = bytes_view[:, 0] | (bytes_view[:, 1] << 8) | (bytes_view[:, 2] << 16)
            signed = np.where(signed & 0x800000, signed - 0x1000000, signed)
            values = signed.astype(np.float64) / 8388608.0
        elif bits == 32:
            values = np.frombuffer(data, dtype='<i4').astype(np.float64) / 2147483648.0
        else:
            raise ValueError('unsupported PCM WAV bit depth')
    elif audio_format == 3:
        if bits == 32:
            values = np.frombuffer(data, dtype='<f4').astype(np.float64)
        elif bits == 64:
            values = np.frombuffer(data, dtype='<f8').astype(np.float64)
        else:
            raise ValueError('unsupported float WAV bit depth')
    else:
        raise ValueError('unsupported WAV encoding')
    if values.size % channels:
        raise ValueError('WAV data is not frame aligned')
    if channels > 1:
        values = values.reshape(-1, channels).mean(axis=1)
    return values, rate, channels


class AudioDetector:
    """Feature extraction and explicit scoring for windowed mono audio."""

    def __init__(
        self,
        *,
        sample_rate=DEFAULT_SAMPLE_RATE,
        window_s=DEFAULT_WINDOW_S,
        hop_s=DEFAULT_HOP_S,
        channels=1,
        n_mels=40,
        n_mfcc=13,
        frame_ms=25.0,
        frame_hop_ms=10.0,
        n_fft=None,
        fmin=20.0,
        fmax=None,
        silence_rms=1e-4,
        model_path=None,
        normalizer_path=None,
        threshold=None,
        scoring_adapter=None,
        normalizer=None,
        is_test_fixture=False,
        **options,
    ):
        if options:
            raise TypeError(f'unknown audio options: {", ".join(sorted(options))}')
        self.sample_rate = _validate_int(sample_rate, 'sample_rate')
        if not 1 <= self.sample_rate <= 1_000_000:
            raise ValueError('sample_rate out of range')
        self.window_s = _validate_positive(window_s, 'window_s')
        self.hop_s = _validate_positive(hop_s, 'hop_s')
        if self.hop_s > self.window_s:
            raise ValueError('hop_s must not exceed window_s')
        self.channels = _validate_int(channels, 'channels')
        if self.channels > 32:
            raise ValueError('channels out of range')
        self.n_mels = _validate_int(n_mels, 'n_mels')
        self.n_mfcc = _validate_int(n_mfcc, 'n_mfcc')
        if self.n_mfcc > self.n_mels:
            raise ValueError('n_mfcc must not exceed n_mels')
        self.frame_ms = _validate_positive(frame_ms, 'frame_ms')
        self.frame_hop_ms = _validate_positive(frame_hop_ms, 'frame_hop_ms')
        self.frame_len = max(1, int(round(self.frame_ms * self.sample_rate / 1000.0)))
        self.frame_hop = max(1, int(round(self.frame_hop_ms * self.sample_rate / 1000.0)))
        if n_fft is None:
            n_fft = max(512, 1 << (self.frame_len - 1).bit_length())
        self.n_fft = _validate_int(n_fft, 'n_fft')
        if self.frame_len > self.n_fft:
            raise ValueError('n_fft must be >= frame length')
        self.fmin = float(fmin)
        self.fmax = float(self.sample_rate / 2.0 if fmax is None else fmax)
        self.silence_rms = _validate_positive(silence_rms, 'silence_rms', allow_zero=True)
        self.window_samples = max(1, int(round(self.window_s * self.sample_rate)))
        self.hop_samples = max(1, int(round(self.hop_s * self.sample_rate)))
        self.feature_dim = 1 + self.n_mels + self.n_mfcc
        self.is_test_fixture = bool(is_test_fixture)

        self._mel_bank = _mel_filterbank(self.sample_rate, self.n_fft, self.n_mels, self.fmin, self.fmax)
        self._dct = _dct_matrix(self.n_mels, self.n_mfcc)
        self._window = np.hanning(self.frame_len)

        if scoring_adapter is not None and model_path:
            raise ValueError('configure either scoring_adapter or model_path, not both')
        if normalizer is not None and normalizer_path:
            raise ValueError('configure either normalizer or normalizer_path, not both')

        self.normalizer = None
        self._normalizer_error = None
        if isinstance(normalizer, FeatureNormalizer):
            self.normalizer = normalizer
        elif normalizer is not None:
            self._normalizer_error = 'normalizer_invalid'
        elif normalizer_path:
            try:
                self.normalizer = FeatureNormalizer.load(normalizer_path)
            except Exception:
                self._normalizer_error = 'normalizer_load_failed'
        if self.normalizer is not None:
            try:
                self.normalizer.check_compatibility(FEATURE_VERSION, self.feature_dim)
            except ValueError:
                self._normalizer_error = 'normalizer_incompatible'
                self.normalizer = None

        self.scoring_adapter = None
        self._model_error = None
        if scoring_adapter is not None:
            self.scoring_adapter = scoring_adapter
        elif model_path:
            try:
                self.scoring_adapter = IsolationForestAdapter.load(
                    model_path, feature_version=FEATURE_VERSION, feature_dim=self.feature_dim)
            except Exception:
                self._model_error = 'model_load_failed'
        if self.scoring_adapter is not None:
            check = getattr(self.scoring_adapter, 'check_compatibility', None)
            try:
                if callable(check):
                    check(FEATURE_VERSION, self.feature_dim)
                else:
                    if getattr(self.scoring_adapter, 'feature_version', None) != FEATURE_VERSION:
                        raise ValueError('adapter feature_version mismatch')
                    if getattr(self.scoring_adapter, 'feature_dim', None) != self.feature_dim:
                        raise ValueError('adapter feature_dim mismatch')
                if not callable(getattr(self.scoring_adapter, 'score', None)):
                    raise ValueError('adapter has no score method')
            except Exception:
                self._model_error = 'model_incompatible'
                self.scoring_adapter = None

        self._threshold = None
        self._threshold_error = None
        if threshold is not None:
            parsed = _finite_float(threshold)
            if parsed is None:
                self._threshold_error = 'threshold_invalid'
            else:
                self._threshold = parsed

    def _sample_meta(self, meta, start, duration):
        meta = meta if isinstance(meta, dict) else {}
        timestamp = _finite_float(meta.get('timestamp_s'))
        start = _finite_float(start)
        end = None if start is None or duration is None else start + float(duration)
        position = _finite_float(meta.get('position_m'))
        if meta.get('position_m') in ('', None):
            position = None
        return {
            'run_id': meta.get('run_id'),
            'sample_id': meta.get('sample_id'),
            'clock_type': meta.get('clock_type'),
            'timestamp_s': timestamp,
            'position_m': position,
            'window_start_s': start,
            'window_end_s': end,
        }

    def _extract_features(self, mono, input_rate):
        rms = float(np.sqrt(np.mean(np.square(mono))))
        peak = float(np.max(np.abs(mono)))
        silent = rms < self.silence_rms
        working = _resample(mono, input_rate, self.sample_rate)
        if working.size < self.frame_len:
            framed_source = np.pad(working, (0, self.frame_len - working.size))
        else:
            framed_source = working
        frame_count = 1 + (framed_source.size - self.frame_len) // self.frame_hop
        frames = np.lib.stride_tricks.sliding_window_view(framed_source, self.frame_len)[::self.frame_hop][:frame_count]
        spectrum = np.fft.rfft(frames * self._window, n=self.n_fft, axis=-1)
        power = np.square(np.abs(spectrum))
        mel_energy = power @ self._mel_bank.T
        log_mel = np.log(mel_energy + 1e-10)
        mfcc = log_mel @ self._dct.T
        log_mel_mean = log_mel.mean(axis=0)
        mfcc_mean = mfcc.mean(axis=0)
        vector = np.concatenate(([rms], log_mel_mean, mfcc_mean))
        duration = float(mono.size) / float(input_rate)
        metrics = {
            'sample_rate': self.sample_rate,
            'input_sample_rate': int(input_rate) if float(input_rate).is_integer() else float(input_rate),
            'duration_s': duration,
            'frame_count': int(frame_count),
            'rms': rms,
            'rms_dbfs': None if rms <= 0.0 else float(20.0 * math.log10(rms)),
            'peak': peak,
            'silent': bool(silent),
            'feature_version': FEATURE_VERSION,
            'feature_order': FEATURE_ORDER,
            'feature_dim': self.feature_dim,
            'feature_vector': [float(x) for x in vector],
            'log_mel_mean': [float(x) for x in log_mel_mean],
            'mfcc_mean': [float(x) for x in mfcc_mean],
        }
        return vector, metrics, silent

    def analyze_window(self, samples, sample_rate, meta=None):
        """Analyze one PCM window and return a schema ``sound`` result."""
        meta = meta if isinstance(meta, dict) else {}
        sample = self._sample_meta(meta, None, None)
        if samples is None:
            return result('sound', 'no_input', reason='no_audio', sample=sample)
        try:
            rate = _finite_float(sample_rate)
            if rate is None or rate <= 0:
                raise AudioInputError('invalid_sample_rate')
            mono, input_channels = _to_mono(samples)
            if mono.size == 0:
                raise AudioInputError('no_audio')
        except AudioInputError as exc:
            status = 'no_input' if exc.reason == 'no_audio' else 'invalid_input'
            return result('sound', status, reason=exc.reason, sample=sample)

        duration = float(mono.size) / rate
        sample = self._sample_meta(meta, _finite_float(meta.get('timestamp_s')), duration)
        vector, metrics, silent = self._extract_features(mono, rate)
        metrics['channels'] = int(input_channels)

        if silent:
            return result('sound', 'not_ready', reason='silent', metrics=metrics,
                          sample=sample, is_test_fixture=self.is_test_fixture)

        if self.scoring_adapter is None:
            reason = self._model_error or 'model_missing'
            return result('sound', 'not_ready', reason=reason, metrics=metrics,
                          sample=sample, is_test_fixture=self.is_test_fixture)

        if self._normalizer_error is not None:
            return result('sound', 'uncalibrated', reason=self._normalizer_error, metrics=metrics,
                          sample=sample, is_test_fixture=self.is_test_fixture)

        if self._threshold is None:
            reason = self._threshold_error or 'threshold_missing'
            return result('sound', 'uncalibrated', reason=reason, metrics=metrics,
                          sample=sample, is_test_fixture=self.is_test_fixture)

        vector_for_score = vector
        if self.normalizer is not None:
            vector_for_score = self.normalizer.transform(vector_for_score)
            metrics['normalized'] = True
        else:
            metrics['normalized'] = False
        try:
            score = self.scoring_adapter.score(vector_for_score)
            score = _finite_float(score)
            if score is None:
                raise ValueError('non-finite score')
        except Exception:
            return result('sound', 'error', reason='scoring_failed', metrics=metrics,
                          sample=sample, is_test_fixture=self.is_test_fixture)
        metrics['threshold'] = self._threshold
        return result(
            'sound', 'ready', detected=bool(score > self._threshold), metrics=metrics,
            sample=sample, anomaly_score=score, is_test_fixture=self.is_test_fixture)

    def iter_wav_results(self, path, *, run_id='offline-audio', sample_id=None,
                         clock_type='file_relative', position_m=None):
        """Yield per-window results for an existing WAV file without generating audio."""
        path = Path(path)
        base_id = sample_id or path.stem
        base_meta = {
            'run_id': run_id,
            'sample_id': base_id,
            'clock_type': clock_type,
            'position_m': position_m,
            'timestamp_s': 0.0,
        }
        if not path.is_file():
            yield result('sound', 'invalid_input', reason='wav_unreadable',
                         sample=self._sample_meta(base_meta, None, None),
                         is_test_fixture=self.is_test_fixture)
            return
        try:
            samples, file_rate, _ = _read_wav(path)
        except (OSError, ValueError, struct.error):
            yield result('sound', 'invalid_input', reason='wav_unreadable',
                         sample=self._sample_meta(base_meta, None, None),
                         is_test_fixture=self.is_test_fixture)
            return
        if samples.size == 0:
            yield result('sound', 'no_input', reason='empty_wav',
                         sample=self._sample_meta(base_meta, None, None),
                         is_test_fixture=self.is_test_fixture)
            return
        window_len = max(1, int(round(self.window_s * file_rate)))
        hop_len = max(1, int(round(self.hop_s * file_rate)))
        positions = list(range(0, samples.size - window_len + 1, hop_len))
        if not positions:
            yield result('sound', 'no_input', reason='insufficient_audio',
                         sample=self._sample_meta(base_meta, None, None),
                         is_test_fixture=self.is_test_fixture)
            return
        for index, start in enumerate(positions):
            meta = dict(base_meta)
            meta['sample_id'] = f'{base_id}_{index:04d}'
            meta['timestamp_s'] = float(start) / float(file_rate)
            yield self.analyze_window(samples[start:start + window_len], file_rate, meta)


class AudioStream:
    """Stateful chunk-to-window adapter for live mixed audio.

    ``push(samples, sample_rate, meta)`` accepts mono or ``(samples, channels)``
    normalized PCM, resamples to the detector rate, buffers across chunk
    boundaries, and returns results for every completed window.
    """

    def __init__(self, detector):
        if not isinstance(detector, AudioDetector):
            raise TypeError('AudioStream requires an AudioDetector')
        self.detector = detector
        self.reset()

    def reset(self):
        self._buffer = np.zeros(0, dtype=np.float64)
        self._buffer_start_s = None
        self._segments = deque()
        self._next_timestamp_s = None

    def _prune_segments(self, start):
        while len(self._segments) > 1 and self._segments[1][0] <= start + 1e-9:
            self._segments.popleft()

    def _meta_at(self, start):
        if not self._segments:
            return {'timestamp_s': start}
        while len(self._segments) > 1 and self._segments[1][0] <= start + 1e-9:
            self._segments.popleft()
        _, _, meta = self._segments[0]
        copy = dict(meta)
        copy['timestamp_s'] = float(start)
        return copy

    def push(self, samples, sample_rate, meta=None):
        meta = meta if isinstance(meta, dict) else {}
        detector = self.detector
        try:
            rate = _finite_float(sample_rate)
            if rate is None or rate <= 0:
                raise AudioInputError('invalid_sample_rate')
            mono, _ = _to_mono(samples)
            if mono.size == 0:
                raise AudioInputError('no_audio')
        except AudioInputError as exc:
            status = 'no_input' if exc.reason == 'no_audio' else 'invalid_input'
            return [result('sound', status, reason=exc.reason,
                           sample=detector._sample_meta(meta, None, None),
                           is_test_fixture=detector.is_test_fixture)]

        timestamp = _finite_float(meta.get('timestamp_s'))
        if timestamp is None:
            timestamp = self._next_timestamp_s if self._next_timestamp_s is not None else 0.0
        resampled = _resample(mono, rate, detector.sample_rate)
        if resampled.size == 0:
            return [result('sound', 'no_input', reason='no_audio',
                           sample=detector._sample_meta(meta, timestamp, None),
                           is_test_fixture=detector.is_test_fixture)]
        chunk_duration = float(resampled.size) / detector.sample_rate

        continuity_keys = ('run_id', 'clock_type')
        reset = False
        if self._buffer.size:
            expected_start = self._buffer_start_s + float(self._buffer.size) / detector.sample_rate
            previous_meta = self._segments[0][2] if self._segments else {}
            reset = (
                any(meta.get(key) != previous_meta.get(key) for key in continuity_keys)
                or timestamp > expected_start + 0.05
                or timestamp < self._buffer_start_s - 0.05
            )
            overlap_s = expected_start - timestamp
            if not reset and overlap_s > 0.05:
                reset = True
            elif not reset and overlap_s > 0.0:
                drop = int(round(overlap_s * detector.sample_rate))
                if drop >= resampled.size:
                    return []
                resampled = resampled[drop:]
                timestamp = self._buffer_start_s + float(self._buffer.size) / detector.sample_rate
                chunk_duration = float(resampled.size) / detector.sample_rate
        if reset or not self._buffer.size:
            if reset:
                self.reset()
            self._buffer = np.zeros(0, dtype=np.float64)
            self._buffer_start_s = timestamp
            self._segments = deque()
        meta_copy = dict(meta)
        meta_copy['timestamp_s'] = float(timestamp)
        if not self._segments:
            self._segments.append((float(timestamp), float(timestamp) + chunk_duration, meta_copy))
        else:
            self._segments.append((float(timestamp), float(timestamp) + chunk_duration, meta_copy))
        self._buffer = np.concatenate((self._buffer, resampled))
        self._next_timestamp_s = self._buffer_start_s + float(self._buffer.size) / detector.sample_rate

        results = []
        while self._buffer.size >= detector.window_samples:
            window = self._buffer[:detector.window_samples].copy()
            start = self._buffer_start_s
            window_meta = self._meta_at(start)
            results.append(detector.analyze_window(window, detector.sample_rate, window_meta))
            advance = min(detector.hop_samples, self._buffer.size)
            self._buffer = self._buffer[advance:]
            self._buffer_start_s += float(advance) / detector.sample_rate
            self._prune_segments(self._buffer_start_s)
        if self._buffer.size:
            self._next_timestamp_s = self._buffer_start_s + float(self._buffer.size) / detector.sample_rate
        else:
            self._buffer_start_s = self._next_timestamp_s
            self._segments.clear()
        return results
