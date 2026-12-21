# Security

## Secrets

FUSE has one optional secret: an OpenAI API key, used only when `FUSE_LLM_PROVIDER=openai`.

- **Environment only.** The key is read from `OPENAI_API_KEY` by the official `openai` client. FUSE never reads it into its own variables, writes it to disk, logs it, prints it, or shows it in the dashboard. `OpenAIProvider` only checks whether the variable is set.
- **Never committed.** `.env` is in `.gitignore`. `.env.example` lists the variable names with no values. CI needs no secrets: every test uses the deterministic `FakeLLMProvider`.
- **Opt-in.** With no key set, the OpenAI provider cannot be constructed. The CLI reports the error; the dashboard falls back to the built-in provider and says so in the sidebar.

To use it locally:

```bash
cp .env.example .env        # then fill in OPENAI_API_KEY; .env is ignored by git
set -a; source .env; set +a
pip install -e ".[openai]"
FUSE_LLM_PROVIDER=openai streamlit run fuse/dashboard/app.py
```

If a key is ever committed by mistake, revoke it with the provider first, then remove it from history.

## What is sent to the model

Only the facts block the agent builds (department names, months, budget and actual totals, variances, driver category, anomaly counts) plus the system prompt. No transaction rows, payee ids or ledger entries are sent. All of it is synthetic.

## Data

There is no sensitive data in this project. All records are synthetic (see DATA.md). The database URL may contain credentials when PostgreSQL is used; set it through `FUSE_DATABASE_URL` and keep it out of the repository. The CLI masks the password when it prints the URL.

## Other notes

- SQL is parameterised through SQLAlchemy `text()` bind parameters. The only interpolated fragments are column names and clauses built from fixed strings in code, never user input.
- The dashboard has no authentication and is intended for local use. Do not expose it publicly without putting authentication in front of it.

## Reporting

This is a personal portfolio project. Please report issues through the repository's GitHub issue tracker.
