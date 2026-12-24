using System;
using System.Threading;
using UnityEngine;

/// <summary>
/// Captures the final mixed audio of the active AudioListener without altering it.
/// Attach to the same GameObject as the active AudioListener (PerceptionBridge can
/// add it automatically). OnAudioFilterRead runs on the audio thread: the ring
/// buffer uses a non-blocking TryEnter so the audio thread is never blocked, and
/// the incoming float[] is only read, never modified.
/// </summary>
[AddComponentMenu("Perception/Perception Audio Tap")]
[DisallowMultipleComponent]
public sealed class PerceptionAudioTap : MonoBehaviour
{
    public const int MaxSupportedChannels = 8;

    private readonly object gate = new object();

    private float[] ring;
    private int channels = 2;
    private int sampleRate = 48000;
    private int capacityFrames;

    private int readPos;
    private int writePos;
    private int countFrames;

    // Absolute frame index of the sample at readPos in the current stream.
    private long headFrameIndex;

    // Counters touched by the audio thread with Interlocked.
    private long callbackCount;
    private long totalFramesSeen;
    private long skippedFrames;

    private long droppedFrames;
    private volatile int observedChannels;

    public int Channels
    {
        get { lock (gate) { return channels; } }
    }

    public int SampleRate
    {
        get { lock (gate) { return sampleRate; } }
    }

    public int QueuedFrames
    {
        get { lock (gate) { return countFrames; } }
    }

    public long CallbackCount
    {
        get { return Interlocked.Read(ref callbackCount); }
    }

    public long TotalFramesSeen
    {
        get { return Interlocked.Read(ref totalFramesSeen); }
    }

    public int ObservedChannels
    {
        get { return observedChannels; }
    }

    public bool HasCallback
    {
        get { return Interlocked.Read(ref callbackCount) > 0; }
    }

    public void GetStats(out long callbacks, out long framesSeen, out long framesDropped, out int queued)
    {
        lock (gate)
        {
            callbacks = Interlocked.Read(ref callbackCount);
            framesSeen = Interlocked.Read(ref totalFramesSeen);
            framesDropped = droppedFrames + Interlocked.Read(ref skippedFrames);
            queued = countFrames;
        }
    }

    /// <summary>
    /// (Re)allocates the bounded ring buffer from the main thread. Must be called
    /// before audio is read; any queued audio is discarded.
    /// </summary>
    public void Configure(int rate, int channelCount, int maxBufferedSeconds)
    {
        if (rate < 8000 || rate > 192000) rate = 48000;
        if (channelCount < 1 || channelCount > MaxSupportedChannels) channelCount = 2;
        if (maxBufferedSeconds < 1) maxBufferedSeconds = 1;
        if (maxBufferedSeconds > 10) maxBufferedSeconds = 10;

        lock (gate)
        {
            sampleRate = rate;
            channels = channelCount;
            capacityFrames = Mathf.Max(rate / 2, rate * maxBufferedSeconds);
            ring = new float[capacityFrames * channels];
            readPos = 0;
            writePos = 0;
            countFrames = 0;
            headFrameIndex = 0;
            droppedFrames = 0;
        }

        Interlocked.Exchange(ref totalFramesSeen, 0);
        Interlocked.Exchange(ref skippedFrames, 0);
        observedChannels = channelCount;
    }

    // Unity audio thread callback. Do not modify data.
    private void OnAudioFilterRead(float[] data, int channelCount)
    {
        if (data == null || data.Length == 0) return;

        Interlocked.Increment(ref callbackCount);
        observedChannels = channelCount;

        if (channelCount < 1 || channelCount > MaxSupportedChannels) return;
        int frames = data.Length / channelCount;
        if (frames <= 0) return;

        long blockStart = Interlocked.Add(ref totalFramesSeen, frames) - frames;

        if (!Monitor.TryEnter(gate, 0))
        {
            // Never wait on the main thread: drop this block and keep the timeline honest.
            Interlocked.Add(ref skippedFrames, frames);
            return;
        }

        try
        {
            if (ring == null) return;
            if (channelCount != channels)
            {
                Interlocked.Add(ref skippedFrames, frames);
                return;
            }

            int ch = channels;
            int cap = capacityFrames;

            // If a block was skipped, the ring is no longer contiguous with the new block.
            if (countFrames > 0 && headFrameIndex + countFrames != blockStart)
            {
                droppedFrames += countFrames;
                countFrames = 0;
                readPos = writePos;
                headFrameIndex = blockStart;
            }
            else if (countFrames == 0)
            {
                headFrameIndex = blockStart;
            }

            int srcFrame = 0;
            int copyFrames = frames;

            if (copyFrames > cap)
            {
                // A single block larger than the whole buffer: keep only its newest tail.
                int cut = copyFrames - cap;
                srcFrame += cut;
                copyFrames -= cut;
                droppedFrames += countFrames + cut;
                countFrames = 0;
                readPos = writePos;
                headFrameIndex = blockStart + srcFrame;
            }
            else if (countFrames + copyFrames > cap)
            {
                int dropOld = countFrames + copyFrames - cap;
                readPos = (readPos + dropOld) % cap;
                countFrames -= dropOld;
                headFrameIndex += dropOld;
                droppedFrames += dropOld;
            }

            CopyIn(data, srcFrame, copyFrames, ch, cap);
            writePos = (writePos + copyFrames) % cap;
            countFrames += copyFrames;
        }
        finally
        {
            Monitor.Exit(gate);
        }
    }

    private void CopyIn(float[] data, int srcFrame, int frames, int ch, int cap)
    {
        int srcOffset = srcFrame * ch;
        int totalSamples = frames * ch;
        if (writePos + frames <= cap)
        {
            Array.Copy(data, srcOffset, ring, writePos * ch, totalSamples);
            return;
        }
        int firstFrames = cap - writePos;
        Array.Copy(data, srcOffset, ring, writePos * ch, firstFrames * ch);
        Array.Copy(data, srcOffset + firstFrames * ch, ring, 0, (frames - firstFrames) * ch);
    }

    /// <summary>
    /// Main-thread read. Copies at most maxFrames interleaved frames. The absolute
    /// frame index of the first copied frame is reported for continuous timestamps.
    /// </summary>
    public bool TryReadFrames(float[] dest, int maxFrames, out int framesRead, out long firstFrameIndex)
    {
        framesRead = 0;
        firstFrameIndex = 0;
        if (dest == null || maxFrames <= 0) return false;

        lock (gate)
        {
            if (ring == null || countFrames == 0) return false;
            int ch = channels;
            int cap = capacityFrames;
            int f = Mathf.Min(maxFrames, countFrames, dest.Length / ch);
            if (f <= 0) return false;

            firstFrameIndex = headFrameIndex;
            int totalSamples = f * ch;
            if (readPos + f <= cap)
            {
                Array.Copy(ring, readPos * ch, dest, 0, totalSamples);
            }
            else
            {
                int firstFrames = cap - readPos;
                Array.Copy(ring, readPos * ch, dest, 0, firstFrames * ch);
                Array.Copy(ring, 0, dest, firstFrames * ch, (f - firstFrames) * ch);
            }

            readPos = (readPos + f) % cap;
            headFrameIndex += f;
            countFrames -= f;
            if (countFrames == 0) readPos = writePos;
            framesRead = f;
            return true;
        }
    }
}
