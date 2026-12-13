# Data

Raw and processed market data are local-only and ignored by Git. Do not publish Yahoo Finance or other licensed provider data. Synthetic fixtures are safe to publish. The engine expects aligned daily Open, High, Low, Close, adjusted Close and optionally Volume frames with dates as the index; verified NSE sessions, split events and LIQUIDBEES returns/distributions should be supplied separately. Phase 3 will formalise ingestion and provenance.
