# AI judgment

- **Where AI helped:** draft the pandas cleaning and unit-economics pipeline, the DuckDB staging/query layer, and the Streamlit layout. The checked business numbers come from rerunning those scripts against the supplied tables.
- **How I checked it:** reconciled raw and clean row counts; compared all 12 reviewed DuckDB query outputs to the Python analysis; checked city and pre-period experiment balance; and backtested the weekday forecast on launch weeks 7–8.
- **One place the first draft was wrong:** the first DuckDB city view selected the original orders.city field even after it had created a canonical store-city field. The 12-query run split Bengaluru, Mumbai, Gurugram, and Hyderabad into aliases and gave the wrong city totals and night margin. Comparing against the Python outputs exposed the mismatch; the staging view now excludes the raw city field and uses the store's canonical city.
- **Chat status:** the dashboard runs only the 12 reviewed questions with their checked DuckDB SQL. It does not generate SQL from custom prompts, call an AI API, or use an API key.

