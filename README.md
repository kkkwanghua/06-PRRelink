# PRRelink v1.0.0

Local desktop tool for Adobe Premiere `.prproj` files.

Features:

- Batch process multiple Premiere projects in one run.
- Chain platform relink and version rewrite in the same execution.
- Relink project paths between macOS and Windows roots.
- Best-effort version rewrite for Premiere Pro 2019 / 2020 / 2021 / 2022.
- Always writes a new `.prproj` file by default.

## Notes

- The `PR2020` action is a version-gate rewrite, not a true lossless downgrade.
- The GUI can run `platform relink + version rewrite` together on the same file list.
- While running, the Execute button becomes Stop. Stopping cancels the remaining queue and attempts to stop the current relink step cooperatively.
- On first open in Premiere Pro 2020, Premiere may show a repair/damaged-project prompt once.
- If Premiere can continue opening and then save the project, that behavior is currently expected.

## Run

```bash
cd /Users/admin/Documents/MRH/CodeBuddyCN/06-PRRelink
python3 main.py
```

You can also launch:

```bash
/Users/admin/Documents/MRH/CodeBuddyCN/06-PRRelink/PRRelink.command
```

## Test

```bash
cd /Users/admin/Documents/MRH/CodeBuddyCN/06-PRRelink
python3 -m unittest discover -s tests -v
```
