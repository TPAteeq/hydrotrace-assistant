# Architecture notes

These diagrams render on GitHub. The report has the same diagrams drawn for print.

## Components

```mermaid
flowchart TB
    U([Grower at terminal]) --> CLI[cli.py / app.py<br/>HydroTraceApp.chat]
    CLI --> DM[dialogue.py<br/>DialogueManager]
    DM <--> NLU[nlu/<br/>RuleParser gates,<br/>LLMParser when unsure]
    NLU -. only when rules are unsure .-> LLM[(Ollama qwen2.5:3b<br/>or Claude)]
    DM --> CO[tools.py<br/>Coordinator]
    CO --> RU[rules.py<br/>crop profiles, harvest gate,<br/>withholding periods]
    CO --> RE[repository.py]
    DM --> RE
    RE --> DB[(SQLite<br/>batches, observations, treatments,<br/>harvests, audit_log, sessions)]
    CO -. optional HTTP .-> PR[(Label printer)]
    DM --> RS[responder.py<br/>status-tagged reply]
    CLI --> LOG[(logs/turns.jsonl)]
```

## Hybrid language understanding

```mermaid
flowchart LR
    T[user text] --> R[RuleParser<br/>regex intent + entities]
    R --> C{rules confident?<br/>keyword matched, yes/no,<br/>reading present, or short}
    C -- yes --> OUT[ParseResult<br/>source=rule]
    C -- no --> M[LLM: intent +<br/>free-text slots only]
    M -- unreachable / bad JSON --> FB[ParseResult<br/>source=rule-fallback]
    M -- intent=unknown --> FB2[rule guess kept<br/>source=rule llm-unsure]
    M -- intent --> V[validate: IDs and numbers<br/>from regex only; free-text<br/>slots only for their intent]
    V --> OUT2[ParseResult<br/>source=llm:openai]
```

`HYDRO_NLU_BACKEND=rule` skips the model entirely, `hybrid` (default) follows the diagram, and `openai` or `anthropic` ask the model for every message with the same validation and fallback. The three are compared in `evidence/nlu_eval_modes.md`.

## One turn

```mermaid
sequenceDiagram
    participant U as User
    participant D as DialogueManager
    participant P as Parser
    participant C as Coordinator
    participant R as Repository/SQLite
    U->>D: "harvested 2 kg from BAS-0001"
    D->>R: BEGIN, load session state
    D->>P: parse(text)
    P-->>D: intent=record_harvest, slots{batch_id, weight_kg}, source=rule
    D->>D: merge into frame, resolve batch, check missing slots
    D->>C: record_harvest(BAS-0001, 2.0)
    C->>R: SAVEPOINT, check rules (status, open issues, recall, age, withholding)
    C-->>D: BLOCKED (open root rot #13)
    C->>R: audit row, RELEASE
    D->>R: save session state, COMMIT
    D-->>U: [BLOCKED] Harvest NOT recorded. ... root rot
```

## Data model

```mermaid
erDiagram
    SEED_LOTS ||--o{ BATCHES : "seeds"
    BATCHES ||--o{ BATCHES : "split into"
    BATCHES ||--o{ OBSERVATIONS : "has"
    BATCHES ||--o{ TREATMENTS : "receives"
    BATCHES ||--o{ HARVESTS : "yields"
    SEED_LOTS { text lot_code PK  text crop  text status }
    BATCHES { text batch_id PK  text seed_lot FK  text parent_batch_id FK  text status  text sown_on }
    OBSERVATIONS { int obs_id PK  text batch_id FK  text kind  real value  text severity  text resolved_on }
    TREATMENTS { int treatment_id PK  text batch_id FK  text applied_on  text product  int withholding_days }
    HARVESTS { text harvest_id PK  text batch_id FK  real weight_kg  text harvested_on }
```

## Dialogue states

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Collecting: request with missing slot
    Idle --> Executing: complete request
    Idle --> Idle: question or plan about a write (answered from the record)
    Collecting --> Collecting: answer, still missing
    Collecting --> Disambiguating: description matches several batches
    Disambiguating --> Collecting: user picks one
    Collecting --> Executing: all slots filled
    Collecting --> Idle: cancel / new request
    Executing --> AwaitingApproval: discard or resolve
    AwaitingApproval --> Executing: yes
    AwaitingApproval --> Idle: no / new request
    Executing --> Idle: reply with status tag
```
