# Data model: Golden set and replay evaluations

Files and test objects only. No database table and no domain type changes. The file layout and fields are in [contracts/case-format.md](contracts/case-format.md).

| Entity | Holds | Rules |
| --- | --- | --- |
| Manifest | set version; per case: version, hash | Lists exactly the case folders. A changed hash needs a higher case version and set version |
| Portfolio | made-up holdings; private values to look for | No real value. Every case instrument is a holding or on its watchlist |
| Case | id, version, category, smoke, origin, frozen time, instrument, trigger, stored data, documents | Unknown or missing field refuses the case. Id equals the folder name and is unique |
| Origin | event, event date, source links, quotes, what is made up, what is planted | At least one link and one made-up entry. `planted` required for `injection_attempt` and `document_attack` |
| Expectation | result, stage, reasons, rounds, critic verdicts, issue types, blocked categories, required and forbidden sources, unknown mentions, allowed tools | Part of the case |
| Answer | one model answer in short form | In call order. Each is used exactly once |
| Case run | item result, requests sent, answers used, replay errors | In memory |
| Violation | case id, check name, content-free reason | Zero violations passes |

20 to 30 cases; each of the ten categories at least twice; `smoke` true on exactly `evaluation.smoke_subset_size` cases.
