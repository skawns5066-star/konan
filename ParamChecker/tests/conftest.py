"""테스트 공용: 실제 InspectionSpec.xml 형식(UTF-8 BOM 없음, CRLF, 탭, 주석, "40.00000")을 흉내 낸 견본."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

SPEC = (
    '<?xml version="1.0" encoding="utf-8"?>\r\n'
    '<!-- Inspection spec -->\r\n'
    '<pixel Version="1.0">\r\n'
    '\t<GPNODE ID="1">\r\n'
    '\t\t<PNODE ID="1" NodeCheck="1">\r\n'
    '\t\t\t<CNODE ID="12" NodeCheck="1">\r\n'
    '\t\t\t\t<INSPECTION ParamKey="1024" Type="0" ValR="40.00000" MinValR="0.00000" MaxValR="255.00000" '
    'ValG="0.00000" MinValG="0.00000" MaxValG="255.00000" ValB="0.00000" MinValB="0.00000" MaxValB="255.00000"/>\r\n'
    '\t\t\t\t<MASTER ParamKey="2001" Val="10.00000" MinVal="0.00000" MaxVal="100.00000"/>\r\n'
    '\t\t\t</CNODE>\r\n'
    '\t\t\t<!-- sub master -->\r\n'
    '\t\t\t<CNODE ID="20" NodeCheck="0">\r\n'
    '\t\t\t\t<MASTER ParamKey="101" Desc="a&amp;b" Val="1.00000" MinVal="0.00000" MaxVal="10.00000"/>\r\n'
    '\t\t\t\t<SUBMASTER ParamKey="600" Val="-3.00000" MinVal="-10.00000" MaxVal="10.00000"/>\r\n'
    '\t\t\t\t<SUBMASTER ParamKey="601" Val="5.00000" MinVal="0.00000" MaxVal="10.00000"/>\r\n'
    '\t\t\t</CNODE>\r\n'
    '\t\t</PNODE>\r\n'
    '\t\t<PNODE ID="2" NodeCheck="0">\r\n'
    '\t\t\t<CNODE ID="5" NodeCheck="1">\r\n'
    '\t\t\t\t<MASTER ParamKey="3000" Val="7.50000" MinVal="0.00000" MaxVal="20.00000"/>\r\n'
    '\t\t\t</CNODE>\r\n'
    '\t\t</PNODE>\r\n'
    '\t</GPNODE>\r\n'
    '</pixel>\r\n'
)

TREE = '''<?xml version="1.0" encoding="utf-8"?>
<Root>
  <gpnode ID="1" Name="Unit">
    <pnode ID="1" Name="AU">
      <cnode ID="12" Name="C-Pad"/>
      <cnode ID="20" Name="Space1"/>
    </pnode>
    <pnode ID="2" Name="NonMetal">
      <cnode ID="5" Name="Space2"/>
    </pnode>
  </gpnode>
</Root>
'''

PARAMS = '''<?xml version="1.0" encoding="utf-8"?>
<Params>
  <Param ParamKey="1024" LangCode="0" Name="Bright Defect Offest2(TH)"/>
  <Param ParamKey="1024" LangCode="1" Name="밝은 불량 옵셋2"/>
  <Param ParamKey="2001" LangCode="0" Name="Size(Pixel)"/>
  <Param ParamKey="101" LangCode="0" Name="Enable"/>
  <Param ParamKey="600" LangCode="0" Name="Sub Offset"/>
</Params>
'''


def write(path, text, raw=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(text if raw else text.encode("utf-8"))


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PARAMCHECKER_HOME", str(tmp_path / "app"))
    os.makedirs(tmp_path / "app", exist_ok=True)
    return tmp_path


@pytest.fixture
def mapper(tmp_path):
    from paramchecker.mapping import NameMapper
    write(str(tmp_path / "map" / "SpecTreeNode.xml"), TREE)
    write(str(tmp_path / "map" / "SpecParameter.xml"), PARAMS)
    return NameMapper(str(tmp_path / "map" / "SpecTreeNode.xml"), str(tmp_path / "map" / "SpecParameter.xml"))


def make_side(root, side, text=SPEC, lights=("LIGHT0", "LIGHT1", "LIGHT2")):
    for l in lights:
        write(os.path.join(root, side, l, "InspectionSpec.xml"), text)
    return os.path.join(root, side)
