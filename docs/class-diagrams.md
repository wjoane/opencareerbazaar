# Class diagrams

The initial implementation should keep domain models simple. These diagrams describe service responsibilities, not necessarily exact class names.

## Domain services

```mermaid
classDiagram
    class JobIngestionService {
      +ingest_source(source_id)
      +ingest_url(url)
    }

    class JobNormalizer {
      +normalize(raw_posting) NormalizedJob
    }

    class DeduplicationService {
      +find_candidates(job) Candidate[]
      +decide(job, candidates) DedupDecision
    }

    class ResumeParser {
      +parse(file) ResumeText
    }

    class ProfileExtractor {
      +extract(resume_text, answers) UserProfile
    }

    class LabelingWorkflow {
      +label(profile_id, job_id) MatchLabel
    }

    class RankingService {
      +score(profile_id, job_id) MatchScore
      +batch_score(profile_id) MatchScore[]
    }

    class ApplicationAssistant {
      +generate_resume(application_id) GeneratedDocument
      +generate_cover_letter(application_id) GeneratedDocument
    }

    JobIngestionService --> JobNormalizer
    JobIngestionService --> DeduplicationService
    LabelingWorkflow --> RankingService
    ApplicationAssistant --> LabelingWorkflow
```

## AI abstractions

```mermaid
classDiagram
    class LLMGateway {
      +chat(request) LLMResponse
      +structured(request, schema) T
      +embed(texts) Embedding[]
    }

    class Retriever {
      +retrieve(query, filters) Chunk[]
    }

    class PromptRegistry {
      +get(name, version) PromptTemplate
    }

    class Evaluator {
      +evaluate(input, output) EvaluationResult
    }

    Retriever --> LLMGateway
    Evaluator --> LLMGateway
```
