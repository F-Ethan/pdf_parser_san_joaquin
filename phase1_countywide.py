# phase1_countywide.py
import pdfplumber
import pandas as pd

pdf_path = "November 2 2010 Statement of Votes Cast.pdf"
pages_to_check = range(8, 22)  # pages 9–21 (0-indexed + 1)

with pdfplumber.open(pdf_path) as pdf:
    for page_num in pages_to_check:
        page = pdf.pages[page_num]
        print(f"\n--- Page {page_num + 1} ---")
        tables = page.extract_tables()
        if tables:
            df = pd.DataFrame(tables[0][1:], columns=tables[0][0])  # assume first row is header
            print(df.head(10))
            df.to_csv(f"debug_countywide_page_{page_num + 1}.csv", index=False)
        else:
            print("No table found — trying stream mode")
            text = page.extract_text()
            lines = text.splitlines()
            for i, line in enumerate(lines[:20], 1):
                print(f"{i:2d} | {line}")