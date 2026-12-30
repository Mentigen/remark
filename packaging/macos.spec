import os
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, copy_metadata
root = Path(SPECPATH).parent
version = (root/'VERSION').read_text().strip()
data, binaries, imports = collect_all('onnx_asr')
binaries.append((os.environ['REMARK_FOCUS'], '.'))
data.extend([(str(root/name), '.') for name in ('VERSION','allowed_signers','technical-ru.txt')])
for package in ('onnx-asr','onnxruntime','huggingface_hub'):
    data += copy_metadata(package)
a = Analysis([str(root/'standalone.py')], pathex=[str(root)], datas=data, binaries=binaries,
             hiddenimports=imports+['huggingface_hub._snapshot_download'], excludes=['tkinter','pytest'])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='Remark Desktop', console=False)
coll = COLLECT(exe,a.binaries,a.datas,name='Remark Desktop')
app = BUNDLE(coll,name='Remark Desktop.app',bundle_identifier='io.github.mentigen.remarkdesktop',
             version=version,info_plist={'CFBundleShortVersionString':version,
             'NSMicrophoneUsageDescription':'Remark записывает голос для локального распознавания на этом Mac',
             'NSHighResolutionCapable':True,'LSMinimumSystemVersion':'14.0'})
