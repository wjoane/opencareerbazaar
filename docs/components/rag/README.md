# RAG pipelines

Status: Planned. Qdrant is available in Compose, but product retrieval/indexing is not wired yet.

## Role

The RAG component retrieves grounded evidence from resumes, job descriptions, generated documents, and application history. It supports matching, LLM labeling, resume tailoring, cover-letter generation, and ATS audits.

## Architecture

```text
Document source
  -> chunker
  -> embedding service
  -> vector store
  -> retriever
  -> optional reranker
  -> evidence package
  -> LLM workflow
```

## Document types

| Type | Source | Retrieval use |
|---|---|---|
| Job description | Job ingestion | Skill and requirement matching. |
| Resume | User upload | Evidence for user experience. |
| Profile | Extracted profile | Preferences and career goals. |
| Generated documents | Application assistant | Consistency checks and reuse. |

## Recommended stack

- Qdrant for vector storage.
- PostgreSQL full-text search for keyword matching.
- LangChain retrievers for orchestration.
- Sentence Transformers for local embeddings.
- Cross-encoder reranker after baseline retrieval works.
- Ragas and custom fixtures for retrieval evaluation.

## Retrieval contract

Every retrieved chunk should include:

- `chunk_id`
- `source_type`
- `source_id`
- `text`
- `score`
- `metadata`

## Implementation guidance

- Keep chunking deterministic.
- Store chunk metadata in PostgreSQL and vectors in Qdrant.
- Use metadata filters for user-owned data.
- Never retrieve another user's resume chunks.
- Add tests for top-k retrieval, filtering, and empty results.
