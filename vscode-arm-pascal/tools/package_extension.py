"""Package the self-contained extension into an installable VSIX."""
from pathlib import Path
import json
import zipfile
from xml.sax.saxutils import escape

ROOT=Path(__file__).resolve().parents[1]
cfg=json.loads((ROOT/'package.json').read_text())
dest=ROOT/'dist'/f"{cfg['name']}-{cfg['version']}.vsix"
dest.parent.mkdir(exist_ok=True)
manifest=f'''<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011">
<Metadata>
<Identity Language="en-US" Id="{cfg['name']}" Version="{cfg['version']}" Publisher="{cfg['publisher']}"/>
<DisplayName>{escape(cfg['displayName'])}</DisplayName><Description xml:space="preserve">{escape(cfg['description'])}</Description>
<Categories>Debuggers,Programming Languages</Categories>
<Properties>
<Property Id="Microsoft.VisualStudio.Code.Engine" Value="{cfg['engines']['vscode']}"/>
<Property Id="Microsoft.VisualStudio.Code.ExtensionDependencies" Value="{','.join(cfg['extensionDependencies'])}"/>
<Property Id="Microsoft.VisualStudio.Code.ExtensionKind" Value="workspace"/>
</Properties><License>extension/LICENSE</License></Metadata>
<Installation><InstallationTarget Id="Microsoft.VisualStudio.Code"/></Installation><Dependencies/>
<Assets><Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true"/>
<Asset Type="Microsoft.VisualStudio.Services.Content.Details" Path="extension/README.md" Addressable="true"/>
<Asset Type="Microsoft.VisualStudio.Services.Content.License" Path="extension/LICENSE" Addressable="true"/></Assets>
</PackageManifest>'''
content_types='''<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="json" ContentType="application/json"/><Default Extension="js" ContentType="application/javascript"/>
<Default Extension="css" ContentType="text/css"/>
<Default Extension="py" ContentType="text/plain"/><Default Extension="cfg" ContentType="text/plain"/>
<Default Extension="md" ContentType="text/markdown"/><Default Extension="vsixmanifest" ContentType="text/xml"/>
<Override PartName="/extension/LICENSE" ContentType="text/plain"/></Types>'''
with zipfile.ZipFile(dest,'w',zipfile.ZIP_DEFLATED) as z:
    z.writestr('extension.vsixmanifest',manifest)
    z.writestr('[Content_Types].xml',content_types)
    for name in ['package.json','README.md','LICENSE']:
        z.write(ROOT/name,'extension/'+name)
    for folder in ['src','backend','resources']:
        for p in (ROOT/folder).rglob('*'):
            if p.is_file() and '__pycache__' not in p.parts:
                z.write(p,'extension/'+p.relative_to(ROOT).as_posix())
print(dest)
