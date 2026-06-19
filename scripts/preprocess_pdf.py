"""General-purpose PDF preprocessing via pikepdf.

Some Standards Australia PDFs use compressed cross-reference/object streams
(/ObjStm) that cause pdfminer (and therefore pdfplumber, which wraps it) to
hang indefinitely on certain pages — observed on AS/NZS 3500.3:2021, page 2
onward. Re-saving the PDF with pikepdf, with object streams disabled and
content streams normalised, produces a structurally simpler file that
pdfminer can parse without hanging, while the rendered page content is
unchanged.

Usage:
    python scripts/preprocess_pdf.py <input.pdf> <output.pdf>
"""

from __future__ import annotations

import sys
from pathlib import Path

import pikepdf


def preprocess_pdf(input_path: str | Path, output_path: str | Path) -> None:
    """Re-save a PDF with object streams disabled and content normalised.

    Args:
        input_path: Path to the source PDF.
        output_path: Path to write the processed PDF to. May be the same
            file as input_path only if the caller has already backed up
            the original elsewhere.
    """
    input_path = Path(input_path)
    output_path = Path(output_path)

    with pikepdf.open(input_path) as pdf:
        pdf.save(
            output_path,
            object_stream_mode=pikepdf.ObjectStreamMode.disable,
            normalize_content=True,
        )


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("Usage: python scripts/preprocess_pdf.py <input.pdf> <output.pdf>")
        sys.exit(1)

    src, dst = sys.argv[1], sys.argv[2]
    print(f"Preprocessing '{src}' -> '{dst}' ...")
    preprocess_pdf(src, dst)
    print("Done.")
