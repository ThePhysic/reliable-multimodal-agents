"""Check every packaged Python module, migration and data file against the checkout."""

import argparse
from importlib.metadata import PathDistribution
from pathlib import Path
import zipfile


def check(wheel):
    with zipfile.ZipFile(wheel) as archive:
        if archive.testzip() is not None:
            raise ValueError("Wheel has a damaged member")
        metadata = next(name for name in archive.namelist() if name.endswith(".dist-info/METADATA"))
        package = PathDistribution(zipfile.Path(archive, metadata.removesuffix("METADATA")))
        if package.metadata["Name"] != "p8-agent-platform":
            raise ValueError("Unexpected package metadata")
        for file in sorted(Path("p8").rglob("*")):
            if file.suffix in {".py", ".sql", ".json", ".jsonl"}:
                if archive.read(file.as_posix()) != file.read_bytes():
                    raise ValueError(f"Wheel content differs for {file}")
        print("Wheel metadata, modules, SQL and datasets verified.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path)
    check(parser.parse_args().wheel)
