import re
from zipfile import ZipFile
import xml.etree.ElementTree as ET

def sheets(path):
    with ZipFile(path) as book:
        strings = [''.join(e.itertext()) for e in ET.fromstring(book.read('xl/sharedStrings.xml'))] if 'xl/sharedStrings.xml' in book.namelist() else []
        for name in sorted(n for n in book.namelist() if re.fullmatch(r'xl/worksheets/sheet\d+\.xml',n)):
            rows=[]
            for row in ET.fromstring(book.read(name)).findall('.//{*}sheetData/{*}row'):
                values={}
                for c in row.findall('{*}c'):
                    v=c.findtext('{*}v')
                    if v is not None:values[re.match('[A-Z]+',c.get('r'))[0]]=strings[int(v)] if c.get('t')=='s' else v
                if values:rows.append(values)
            yield name,rows
