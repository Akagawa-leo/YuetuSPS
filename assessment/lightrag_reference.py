"""Optional LightRAG 1.5.7 chunk retrieval over the vetted reference corpus only."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import tempfile
import unicodedata
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from .contracts import ContractError, load_json_file
from .reference_query import expand_reference_query
from .reference_kb import corpus_content_hash, load_reference_corpus

ROOT = Path(__file__).resolve().parent.parent / 'LocalData' / 'ReferenceLightRAG'
PACKAGE_VERSION = '1.5.7'
INDEX_FORMAT = 'char-ngram-v1'
DIMENSIONS = 4096
_RUNS = re.compile(r'[\u3400-\u9fff]+|[a-z0-9]{2,}')


def _terms(text):
    terms = set()
    for run in _RUNS.findall(unicodedata.normalize('NFKC', text).casefold()):
        if '\u3400' <= run[0] <= '\u9fff':
            terms.update(run[i:i + 2] for i in range(len(run) - 1))
        else:
            terms.add(run)
    return terms


def _plan(root):
    corpus = load_reference_corpus()
    atoms = {a['atom_id']: a for a in corpus['atoms'] + corpus['research_atoms']}
    source_ids = {sid for a in atoms.values() for sid in a['source_ids']}
    digest = corpus_content_hash(corpus)
    manifest = {'index_format': INDEX_FORMAT, 'lightrag_version': PACKAGE_VERSION,
                'corpus_version': corpus['corpus_version'], 'corpus_hash': digest,
                'atom_count': len(atoms), 'source_ids': sorted(source_ids),
                'formal_clauses': False, 'embedding_kind': 'hashed_lexical_features',
                'mode': 'naive', 'graph_edges': 0}
    return Path(root) / f'{INDEX_FORMAT}-{digest}', atoms, manifest


def _lightrag(storage):
    try:
        if version('lightrag-hku') != PACKAGE_VERSION:
            raise ContractError('lightrag_version_mismatch', f'Install lightrag-hku=={PACKAGE_VERSION}')
        import numpy as np
        from lightrag import LightRAG, QueryParam
        from lightrag.utils import EmbeddingFunc, TokenSpan
    except (ImportError, PackageNotFoundError) as exc:
        raise ContractError('lightrag_unavailable', f'Install the optional lightrag-hku=={PACKAGE_VERSION}') from exc

    class LocalTokenizer:
        def encode(self, text):
            return list(map(ord, text))

        def decode(self, tokens):
            return ''.join(map(chr, tokens))

        def truncate_by_token_limit(self, text, limit):
            end = min(len(text), max(0, limit))
            return TokenSpan(0, end, end)

    async def embed(texts):
        vectors = np.zeros((len(texts), DIMENSIONS), dtype=np.float32)
        for i, text in enumerate(texts):
            for term in _terms(text):
                offset = int.from_bytes(hashlib.blake2b(term.encode(), digest_size=8).digest(), 'big')
                vectors[i, offset % DIMENSIONS] = 1
            magnitude = np.linalg.norm(vectors[i])
            if magnitude:
                vectors[i] /= magnitude
        return vectors

    async def no_model(*args, **kwargs):
        raise ContractError('generation_disabled', 'This index does not use an LLM')

    return LightRAG(working_dir=str(storage), workspace='', tokenizer=LocalTokenizer(),
                    embedding_func=EmbeddingFunc(DIMENSIONS, embed, 4096, model_name=INDEX_FORMAT),
                    llm_model_func=no_model, vlm_process_enable=False, enable_llm_cache=False,
                    cosine_better_than_threshold=0.10), QueryParam


def _text(atom):
    return '\n'.join((atom['title'], ' '.join(atom['keywords']), atom['content']))


def _check_index(target, manifest):
    if not target.is_dir() or not (target / 'manifest.json').is_file():
        raise ContractError('reference_index_missing', 'Build the index for the current reference corpus first')
    if load_json_file(target / 'manifest.json') != manifest or not all(
        (target / name).is_file() for name in ('kv_store_text_chunks.json', 'vdb_chunks.json')
    ):
        raise ContractError('reference_index_invalid', f'Index incomplete or incompatible: {target}')


async def build_index(root=ROOT):
    """Build a new immutable-by-version index in staging; reuse a completed index."""
    target, atoms, manifest = _plan(root)
    if target.exists():
        _check_index(target, manifest)
        return {**manifest, 'index': str(target), 'reused': True}
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.build-', dir=target.parent) as staging:
        storage = Path(staging) / 'index'
        rag, _ = _lightrag(storage)
        await rag.initialize_storages()
        try:
            await rag.ainsert_custom_kg({'chunks': [
                {'content': _text(a), 'source_id': aid, 'file_path': aid} for aid, a in atoms.items()
            ]})
        finally:
            await rag.finalize_storages()
        (storage / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
        _check_index(storage, manifest)
        try:
            storage.rename(target)
        except OSError:
            if not target.exists():
                raise
            _check_index(target, manifest)
            return {**manifest, 'index': str(target), 'reused': True}
    return {**manifest, 'index': str(target), 'reused': False}


async def query_index(query, *, limit=3, root=ROOT):
    """Return traceable canonical reference matches, never generated answers."""
    effective_query = expand_reference_query(query.strip()) if isinstance(query, str) and len(query) <= 1024 else ''
    query_terms = _terms(effective_query)
    if not query_terms or type(limit) is not int or not 1 <= limit <= 24:
        raise ContractError('invalid_query', 'Use a searchable query (max 1024 characters) and a limit from 1 to 24')
    target, atoms, manifest = _plan(root)
    _check_index(target, manifest)
    rag, param = _lightrag(target)
    await rag.initialize_storages()
    try:
        result = await rag.aquery_data(effective_query, param=param(mode='naive', enable_rerank=False,
                                                                   chunk_top_k=len(atoms)))
    finally:
        await rag.finalize_storages()
    hits = []
    if result.get('status') == 'success':
        seen = set()
        for chunk in result['data']['chunks']:
            aid = chunk['file_path']
            atom = atoms.get(aid)
            if atom is None or chunk['content'] != _text(atom) or aid in seen:
                raise ContractError('reference_index_result_invalid', 'Chunk could not be verified against the reference corpus')
            seen.add(aid)
            overlap = query_terms & _terms(_text(atom))
            if not overlap:  # A vector collision is not a source match.
                continue
            hits.append({k: atom[k] for k in ('atom_id', 'title', 'content', 'source_ids', 'locator',
                                             'reference_only', 'formal_clause')})
    elif result.get('metadata', {}).get('failure_reason') != 'no_results':
        raise ContractError('reference_query_failed', 'LightRAG did not return retrievable chunks')
    return {**manifest, 'status': 'ok' if hits else 'no_match', 'query': query.strip(), 'hits': hits[:limit]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('build')
    query = commands.add_parser('query')
    query.add_argument('text')
    query.add_argument('--limit', type=int, default=3)
    args = parser.parse_args()
    try:
        result = asyncio.run(build_index() if args.command == 'build' else query_index(args.text, limit=args.limit))
    except (ContractError, OSError, ValueError) as exc:
        print(json.dumps({'status': 'error', 'message': str(exc)}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
