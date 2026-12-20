# Contract: smoke check

`scripts/smoke_providers.py --live --provider massive`, by hand, never in CI. Refuses without `--live` and without `AIR_PROVIDERS__MASSIVE_API_KEY`. Uses the public tickers of the existing script only, at most 5 calls a minute with a pause between, and prints no key and no holding.

Prints for one US listing and one NYSE Arca ETF: whether the CUSIP lookup found one listing, the window's rows and first and last date, whether high, low and volume are present, whether a split list parses, and the status of each call. It exits non-zero when a parse fails.
