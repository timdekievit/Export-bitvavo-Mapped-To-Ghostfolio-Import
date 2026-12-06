import csv
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPT_PATH = Path(__file__).with_name(
    "Export-bitvavo-Mapped-To-Ghostfolio-Import.py"
)
SPEC = importlib.util.spec_from_file_location("bitvavo_converter", SCRIPT_PATH)
converter = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(converter)


class BitvavoConverterTests(unittest.TestCase):
    def test_loads_api_key_from_dotenv_file(self):
        with tempfile.TemporaryDirectory() as directory:
            dotenv_path = Path(directory) / ".env"
            dotenv_path.write_text(
                '# local key\nCOINGECKO_API_KEY="fixture-key" # comment\n',
                encoding="utf-8",
            )

            with patch.dict(os.environ, {}, clear=True):
                converter.load_dotenv(dotenv_path)
                self.assertEqual(os.environ["COINGECKO_API_KEY"], "fixture-key")

    def test_environment_value_takes_precedence_over_dotenv(self):
        with tempfile.TemporaryDirectory() as directory:
            dotenv_path = Path(directory) / ".env"
            dotenv_path.write_text(
                "COINGECKO_API_KEY=file-key\n",
                encoding="utf-8",
            )

            with patch.dict(
                os.environ,
                {"COINGECKO_API_KEY": "environment-key"},
                clear=True,
            ):
                converter.load_dotenv(dotenv_path)
                self.assertEqual(
                    os.environ["COINGECKO_API_KEY"],
                    "environment-key",
                )

    def write_input(self, path, rows):
        with path.open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=converter.REQUIRED_COLUMNS)
            writer.writeheader()
            writer.writerows(rows)

    def fixture_row(self, **overrides):
        row = {
            "Date": "2024-01-02",
            "Type": "buy",
            "Currency": "TST",
            "Amount": "2.5",
            "Quote Currency": "EUR",
            "Quote Price": "12.5",
            "Fee currency": "EUR",
            "Fee amount": "0.25",
            "Status": "Completed",
            "Transaction ID": "synthetic-transaction-001",
        }
        row.update(overrides)
        return row

    def test_converts_trade_using_coingecko_id_and_quote_currency_fee(self):
        with tempfile.TemporaryDirectory() as directory:
            input_path = Path(directory) / "input.csv"
            output_path = Path(directory) / "output.csv"
            self.write_input(input_path, [self.fixture_row()])

            with patch.object(
                converter,
                "fetch_json",
                return_value={"coins": [{"id": "test-token", "symbol": "tst"}]},
            ) as fetch_json:
                counts = converter.convert(input_path, output_path)

            with output_path.open(newline="", encoding="utf-8") as file:
                result = next(csv.DictReader(file))

        self.assertEqual(counts, (1, 0))
        self.assertEqual(result["Code"], "test-token")
        self.assertEqual(result["DataSource"], "COINGECKO")
        self.assertEqual(result["Currency"], "EUR")
        self.assertEqual(result["Quantity"], "2.5")
        self.assertEqual(result["Action"], "buy")
        self.assertEqual(result["Fee"], "0.25")
        self.assertEqual(
            result["Note"],
            "Bitvavo transaction ID: synthetic-transaction-001",
        )
        fetch_json.assert_called_once()

    def test_converts_asset_denominated_fee_to_quote_currency(self):
        with tempfile.TemporaryDirectory() as directory:
            input_path = Path(directory) / "input.csv"
            output_path = Path(directory) / "output.csv"
            self.write_input(
                input_path,
                [self.fixture_row(**{
                    "Type": "sell",
                    "Fee currency": "TST",
                    "Fee amount": "0.1",
                })],
            )

            counts = converter.convert(
                input_path,
                output_path,
                coin_map={"TST": "test-token"},
            )

            with output_path.open(newline="", encoding="utf-8") as file:
                result = next(csv.DictReader(file))

        self.assertEqual(counts, (1, 0))
        self.assertEqual(result["Action"], "sell")
        self.assertEqual(result["Fee"], "1.25")

    def test_skips_non_completed_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            input_path = Path(directory) / "input.csv"
            output_path = Path(directory) / "output.csv"
            self.write_input(
                input_path,
                [self.fixture_row(**{"Status": "Cancelled"})],
            )

            counts = converter.convert(input_path, output_path)

            with output_path.open(newline="", encoding="utf-8") as file:
                result_rows = list(csv.DictReader(file))

        self.assertEqual(counts, (0, 1))
        self.assertEqual(result_rows, [])

    def test_fails_when_coin_symbol_is_ambiguous_without_writing_output(self):
        with tempfile.TemporaryDirectory() as directory:
            input_path = Path(directory) / "input.csv"
            output_path = Path(directory) / "output.csv"
            self.write_input(input_path, [self.fixture_row()])

            with patch.object(
                converter,
                "fetch_json",
                return_value={
                    "coins": [
                        {"id": "test-token", "symbol": "tst"},
                        {"id": "other-test-token", "symbol": "TST"},
                    ]
                },
            ):
                with self.assertRaisesRegex(ValueError, "multiple coins"):
                    converter.convert(input_path, output_path)

            self.assertFalse(output_path.exists())

    def test_rejects_fee_in_an_unrelated_currency(self):
        with tempfile.TemporaryDirectory() as directory:
            input_path = Path(directory) / "input.csv"
            output_path = Path(directory) / "output.csv"
            self.write_input(
                input_path,
                [self.fixture_row(**{
                    "Fee currency": "USD",
                    "Fee amount": "0.5",
                })],
            )

            with self.assertRaisesRegex(ValueError, "Cannot convert fee"):
                converter.convert(
                    input_path,
                    output_path,
                    coin_map={"TST": "test-token"},
                )


if __name__ == "__main__":
    unittest.main()
