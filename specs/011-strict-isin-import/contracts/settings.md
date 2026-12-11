# Contract: `brokers.lookup_links`

```yaml
# config/brokers.yaml (shipped defaults; replace the list in config/local/brokers.yaml)
lookup_links:
  - label: Nasdaq-listed US symbols (no ISINs)
    url: https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt
  - label: Other US-listed symbols (no ISINs)
    url: https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt
  - label: ESMA register of instruments (ISINs, EU and Denmark)
    url: https://registers.esma.europa.eu/publication/searchRegister?core=esma_registers_firds
  - label: Nasdaq Nordic shares
    url: https://www.nasdaqomxnordic.com/shares
  - label: Xetra instrument lists
    url: https://www.xetra.com/xetra-en/instruments
```

- A list, replaced as a whole by a profile or local file, like every list (brd/08).
- `label`: 1 to 80 characters, no control characters. `url`: an absolute `https://` address. Other keys are refused. At most 20 entries. `[]` is allowed and shows no links.
- An invalid entry stops start-up naming the file and the key (`lookup_links.2.url: must be an https address`). Labels and addresses are public and may be shown.
- `config show` lists the setting; it counts in the settings hash. Settings version 8.
- It lives in `config/brokers.yaml`, beside `enabled`, `import_folder` and `max_file_mb`.
