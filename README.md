# Bitvavo to Ghostfolio CSV Converter

This script converts completed Bitvavo buy and sell transactions into a CSV that
Ghostfolio can import. Crypto tickers are resolved to CoinGecko coin IDs, which
Ghostfolio uses as the `Code` with the `COINGECKO` data source.

## Requirements

- Python 3
- A Bitvavo transaction export in CSV format
- Internet access for CoinGecko symbol lookups, unless every currency is mapped
  with `--coin-map`

The script uses only Python's standard library. CoinGecko's current API
documentation specifies a demo API key. Put it in a `.env` file next to the
script:

```dotenv
COINGECKO_API_KEY=YOUR_COINGECKO_DEMO_API_KEY
```

The script loads this file automatically, regardless of the directory you run
it from. Existing environment variables take precedence. `.env` is excluded
from Git; do not commit your API key.

## Usage

```bash
python3 Export-bitvavo-Mapped-To-Ghostfolio-Import.py input.csv output.csv
```

CoinGecko symbols are not always unique. If lookup reports multiple matching
coins, use the correct CoinGecko ID from the CoinGecko coin page:

```bash
python3 Export-bitvavo-Mapped-To-Ghostfolio-Import.py \
  input.csv output.csv --coin-map BTC=bitcoin --coin-map ETH=ethereum
```

Run `--help` to see the command-line options.

## Input CSV

The script expects the Bitvavo export columns:

`Date`, `Type`, `Currency`, `Amount`, `Quote Currency`, `Quote Price`,
`Fee currency`, `Fee amount`, `Status`, and `Transaction ID`.

Only rows with `Status` equal to `Completed` (case-insensitive) and `Type` equal
to `buy` or `sell` are converted. Other statuses are skipped and counted.
Completed transaction types other than buy/sell cause an error rather than
being silently omitted.

## Conversion details

- `Code` is the CoinGecko coin ID, and `DataSource` is `COINGECKO`.
- The Bitvavo `Currency`, `Amount`, and `Quote Price` become the asset code
  lookup, Ghostfolio quantity, and unit price respectively.
- Fee amounts in the quote currency are passed through. Fees charged in the
  traded asset are converted using the transaction's quote price. Fees in any
  other currency are rejected because the export does not provide a reliable
  conversion rate.
- The output columns are `Date`, `Code`, `DataSource`, `Currency`, `Price`,
  `Quantity`, `Action`, `Fee`, and `Note`.

Review the resolved CoinGecko IDs and generated transactions before importing
them into Ghostfolio.
