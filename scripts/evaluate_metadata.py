import os
from rag.metadata_map import get_metadata_for_file

folders = [
    'documents/standards',
    'documents/design_guides',
    'documents/firm_knowledge',
]

for folder in folders:
    if not os.path.exists(folder):
        continue
    for fname in sorted(os.listdir(folder)):
        if not fname.endswith('.pdf'):
            continue
        path = os.path.join(folder, fname)
        meta = get_metadata_for_file(path)
        status = '✓' if meta['standard'] != 'Unknown' else '✗ NO MATCH'
        print(f"{status}  {fname}  →  {meta['standard']}")