---
status: accepted
---

# files writes Excel workbooks in main, with openpyxl

`files.write` turns a table the owner has in a notebook into a file in a scope. It runs in
main for every format, so the table never travels to a runtime. Parquet, CSV, JSON and XML
need only pyarrow and the standard library. Excel needs openpyxl, so openpyxl is in main's
`main` extra, against the rule that main installs no driver of a plugin. Only the files plugin's
`types/excel/` may import it, and it is imported when a workbook is written; main starts and
runs without it (CI's `light main` job). It is pure Python and opens no connection. It brings one
package of its own, et-xmlfile: 250 kB and 18 kB to download, about 900 kB installed.

Main only writes workbooks. Reading one stays in a runtime (`files[excel]`, with defusedxml):
a workbook from outside is XML to be parsed safely, and one main writes is not.

openpyxl makes the workbook: its parts, styles and sheet name. toft writes the rows into the
sheet's part itself. openpyxl's own way to stream rows keeps them in a file of the system's
temp folder, outside `TOFT_HOME`, where a killed process leaves them, and rounds a number to 16
digits.

The other choices were a runtime for Excel alone (a worker start, and the table copied, for the
one format people send to others) and a workbook written wholly by hand (no dependency, but its
styles and parts would be toft's to keep right). The cost is two more packages in main, and a
sheet writer of about 280 lines.
