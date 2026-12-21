# Ask the data setup

The dashboard runs the 12 reviewed brief questions directly from answer_queries.sql without a model key.

For custom questions, add an API key in Streamlit Community Cloud under **App settings → Secrets**. Use Streamlit secrets, not a file committed to GitHub:

```toml
OPENAI_API_KEY = "your-project-scoped-api-key"
OPENAI_MODEL = "gpt-6-luna"
```

The model only drafts SQL. The app validates one read-only SELECT/CTE, blocks write and external file/network functions, then runs it against in-memory registered tables with DuckDB external access disabled. The exact SQL is displayed beside the answer.

The app caps custom model use at 10 calls per browser session and USD 0.02 estimated usage per session, with at most 400 output tokens per call. This is a per-session guard, not an account-wide billing cap. Configure a separate project budget or hard spending limit with the API provider.
