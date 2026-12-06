#!/usr/bin/env python3
import argparse
import csv
import json
import os
import re
import sys
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen


OUTPUT_COLUMNS = [
    "Date",
    "Code",
    "DataSource",
    "Currency",
    "Price",
    "Quantity",
    "Action",
    "Fee",
    "Note",
]

REQUIRED_COLUMNS = [
    "Date",
    "Type",
    "Currency",
    "Amount",
    "Quote Currency",
    "Quote Price",
    "Fee currency",
    "Fee amount",
    "Status",
    "Transaction ID",
]
DOTENV_PATH = Path(__file__).with_name(".env")


def load_dotenv(path):
    try:
        with open(path, encoding="utf-8") as dotenv_file:
            lines = dotenv_file.readlines()
    except FileNotFoundError:
        return

    for line_number, line in enumerate(lines, start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()

        key, separator, value = line.partition("=")
        key = key.strip()
        if not separator or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            raise ValueError(f"{path}:{line_number}: expected KEY=VALUE")

        value = value.strip()
        if value.startswith(("'", '"')):
            closing_quote = value.find(value[0], 1)
            if closing_quote < 0:
                raise ValueError(f"{path}:{line_number}: unmatched quote")
            trailing_text = value[closing_quote + 1:].strip()
            if trailing_text and not trailing_text.startswith("#"):
                raise ValueError(f"{path}:{line_number}: unexpected text after value")
            value = value[1:closing_quote]
        else:
            value = value.split(" #", maxsplit=1)[0].rstrip()

        os.environ.setdefault(key, value)


def fetch_json(request, service):
    try:
        with urlopen(request, timeout=20) as response:
            return json.load(response)
    except HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise ValueError(f"{service} returned HTTP {error.code}: {detail}") from error
    except (URLError, TimeoutError) as error:
        raise ValueError(f"{service} request failed: {error}") from error


def parse_number(value):
    value = value.strip().replace("\u00a0", "").replace(" ", "")
    if not value or value == "-":
        return None

    if "," in value and "." in value:
        if value.rfind(",") > value.rfind("."):
            value = value.replace(".", "").replace(",", ".")
        else:
            value = value.replace(",", "")
    elif "," in value:
        value = value.replace(",", ".")

    try:
        return Decimal(value)
    except InvalidOperation as error:
        raise ValueError(f"Invalid number: {value!r}") from error


def format_number(value):
    return format(value.normalize(), "f") if value else "0"


def parse_date(value):
    for date_format in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(value.strip(), date_format).strftime("%Y-%m-%d")
        except ValueError:
            pass
    raise ValueError(f"Unrecognized date: {value!r}")


def lookup_coingecko_id(symbol, api_key, coin_map, cache):
    symbol = symbol.strip().upper()
    if symbol in coin_map:
        return coin_map[symbol]
    if symbol in cache:
        return cache[symbol]

    query = urlencode({"query": symbol})
    headers = {"User-Agent": "Bitvavo-Ghostfolio-CSV-Converter/1.0"}
    if api_key:
        headers["x-cg-demo-api-key"] = api_key

    request = Request(
        f"https://api.coingecko.com/api/v3/search?{query}",
        headers=headers,
    )
    results = fetch_json(request, "CoinGecko").get("coins", [])
    matches = [
        item
        for item in results
        if item.get("id") and item.get("symbol", "").upper() == symbol
    ]

    if not matches:
        raise ValueError(
            f"CoinGecko has no coin with the exact symbol {symbol!r}."
        )

    if len(matches) > 1:
        candidate_ids = ", ".join(item["id"] for item in matches[:5])
        raise ValueError(
            f"CoinGecko returned multiple coins for {symbol!r}: {candidate_ids}. "
            f"Specify --coin-map {symbol}=<coin-id> to choose the correct asset."
        )

    cache[symbol] = matches[0]["id"]
    return cache[symbol]


def parse_coin_map(values):
    coin_map = {}
    for value in values:
        symbol, separator, coin_id = value.partition("=")
        symbol = symbol.strip().upper()
        coin_id = coin_id.strip()
        if not separator or not symbol or not coin_id:
            raise ValueError(
                f"Invalid coin mapping {value!r}; expected SYMBOL=COINGECKO_ID."
            )
        coin_map[symbol] = coin_id
    return coin_map


def convert(input_path, output_path, api_key=None, coin_map=None):
    with open(input_path, newline="", encoding="utf-8-sig") as source:
        reader = csv.DictReader(source)
        if not reader.fieldnames:
            raise ValueError("The input CSV is empty.")

        header = [name.strip() for name in reader.fieldnames]
        if len(header) != len(set(header)):
            raise ValueError("The input CSV contains duplicate column names.")
        reader.fieldnames = header
        missing = [name for name in REQUIRED_COLUMNS if name not in header]
        if missing:
            raise ValueError(f"Missing CSV columns: {', '.join(missing)}")
        rows = list(reader)

    coin_map = coin_map or {}
    coin_cache = {}
    output_rows = []
    skipped_count = 0

    for line_number, row in enumerate(rows, start=2):
        if not row or not any((value or "").strip() for value in row.values()):
            continue

        try:
            status = (row["Status"] or "").strip().casefold()
            if status != "completed":
                skipped_count += 1
                continue

            action = (row["Type"] or "").strip().casefold()
            if action not in {"buy", "sell"}:
                raise ValueError(
                    f"Unsupported completed transaction type: {row['Type']!r}"
                )

            symbol = (row["Currency"] or "").strip().upper()
            quote_currency = (row["Quote Currency"] or "").strip().upper()
            if not symbol or not quote_currency:
                raise ValueError("Currency or quote currency is empty")

            quantity = parse_number(row["Amount"] or "")
            price = parse_number(row["Quote Price"] or "")
            if quantity is None or price is None:
                raise ValueError("Amount or quote price is empty")

            coin_id = lookup_coingecko_id(
                symbol,
                api_key,
                coin_map,
                coin_cache,
            )

            fee_amount = parse_number(row["Fee amount"] or "")
            fee_currency = (row["Fee currency"] or "").strip().upper()
            fee = abs(fee_amount) if fee_amount is not None else Decimal("0")
            if fee and fee_currency != quote_currency:
                if fee_currency == symbol:
                    fee *= price
                else:
                    raise ValueError(
                        f"Cannot convert fee from {fee_currency} to "
                        f"{quote_currency}; the export has no conversion rate."
                    )

            transaction_id = (row["Transaction ID"] or "").strip()
            note = f"Bitvavo transaction ID: {transaction_id}" if transaction_id else ""

            output_rows.append({
                "Date": parse_date(row["Date"] or ""),
                "Code": coin_id,
                "DataSource": "COINGECKO",
                "Currency": quote_currency,
                "Price": format_number(price),
                "Quantity": format_number(abs(quantity)),
                "Action": action,
                "Fee": format_number(fee),
                "Note": note,
            })
        except ValueError as error:
            raise ValueError(f"CSV row {line_number}: {error}") from error

    with open(output_path, "w", newline="", encoding="utf-8") as destination:
        writer = csv.DictWriter(destination, fieldnames=OUTPUT_COLUMNS)
        writer.writeheader()
        writer.writerows(output_rows)

    return len(output_rows), skipped_count


def main():
    parser = argparse.ArgumentParser(
        description="Convert a Bitvavo export to a Ghostfolio transaction CSV."
    )
    parser.add_argument("input_csv")
    parser.add_argument("output_csv")
    parser.add_argument(
        "--coin-map",
        action="append",
        default=[],
        metavar="SYMBOL=COINGECKO_ID",
        help="Override CoinGecko lookup; may be supplied more than once.",
    )
    args = parser.parse_args()

    try:
        load_dotenv(DOTENV_PATH)
        coin_map = parse_coin_map(args.coin_map)
        converted_count, skipped_count = convert(
            args.input_csv,
            args.output_csv,
            api_key=os.getenv("COINGECKO_API_KEY"),
            coin_map=coin_map,
        )
    except (OSError, ValueError) as error:
        parser.error(str(error))

    print(f"Converted {converted_count} transactions to {args.output_csv}.")
    if skipped_count:
        print(
            f"Skipped {skipped_count} non-completed transaction(s).",
            file=sys.stderr,
        )


if __name__ == "__main__":
    main()
