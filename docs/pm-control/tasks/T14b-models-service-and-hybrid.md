# T14b · Models service, embeddings and hybrid Find

**Phase C** · depends on: T14a · also read: [evaluation.md](../evaluation.md) (8.2, 8.3) · branch `pm/T14b-hybrid-find`

**Goal:** meaning-based matching added to Find, with the best embedding model and reranker for Bulgarian documents, chosen by measurement (R15). Hybrid search is the target design, not a fallback.

**Where:**
- `pm_archive`; `deploy/pmpm/docker-compose.yml` and the staging override (T01);
- `.github/workflows/pmpm-ci.yml`: the backend shards run `postgres:16` (line 54); the `backend-pg` job boots an embedded PostgreSQL from the `pixeltable-pgserver` wheel (line 133), which has no pgvector; the harness boots `postgres:16-alpine`;
- `backend/app/main.py`: the app builds tables with `create_all` at boot, so an ORM model with a vector column fails on a database without pgvector;
- `backend/pyproject.toml`: torch and sentence-transformers are deliberately kept out of the application image.

**Do:**
1. **Models service.** A new compose service, `models`, built from its own image:
   - serves embeddings and reranking over the stack's private network, with the model name in every request and response;
   - uses the server's GPU when present, and has a CPU mode for development;
   - has a health check, and limits on concurrency and memory;
   - the application and the worker call it over HTTP and never load ML libraries themselves.
2. **pgvector:**
   - Switch CI's backend shards and the harness to `pgvector/pgvector:pg16`.
   - A migration runs `CREATE EXTENSION IF NOT EXISTS vector` where the extension is available.
   - Embeddings live in their own table, `pm_chunk_embedding` (chunk, model ID, `vector(1024)`), with an HNSW index. Create it through the migration only, and keep it out of the `create_all` metadata, so databases without pgvector still boot.
   - At startup the app records whether pgvector is present. Without it (the `backend-pg` job, other OCE deployments), Find runs T14a's two retrievers and the status endpoint says semantic search is unavailable. Staging and production require it (T01).
3. **Embeddings:** a worker job (T10) embeds chunks through the models service, using each model's own query and passage formatting. Changing the embedding model re-embeds every chunk through a backfill job.
4. **Query:** add vector nearest neighbours as the third retriever, inside the same permission and filter predicate, and fuse all three with reciprocal rank fusion. Check recall under filters. Use pgvector iterative index scans, or an exact scan when the filtered set is small.
5. **Choose the models by measurement** (evaluation.md 8.2):
   - extend `eval_search.py` to report hit@1 and hit@5 for every embedding candidate, with and without each reranker candidate, on the synthetic set and, with `PM_EVAL_PRIVATE_SET`, on the private set;
   - the best combination becomes the default. If the private set is not yet available, keep multilingual-e5-large-instruct with no reranker, and say so in the PR;
   - an optional Bedrock Knowledge Bases adapter runs only when its variables are set, as a benchmark.
6. **Production:** before this task is deployed, the owner switches production to the pgvector Postgres image (T01's `STAGING.md`).

**Acceptance:**
- Find targets in evaluation.md 8.3 are met by the chosen configuration.
- Every CI job is green, including `backend-pg` without pgvector.
- `EXPLAIN ANALYZE` on 100,000 synthetic pages shows index use for project-scoped vector queries.
- A user never sees a snippet, count or result from a document they cannot open, or from a financial document without financials.
- Tests mock the models service (R10); stopping the models service makes Find fall back to its two text retrievers with a visible notice, not an error.
