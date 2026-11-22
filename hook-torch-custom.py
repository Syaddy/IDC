# Custom PyInstaller hook for torch to avoid cu124 packaging issues
# This hook tells PyInstaller to treat torch as a runtime dependency only
from PyInstaller.utils.hooks import collect_submodules, get_module_file_attribute
from PyInstaller.compat import is_win, is_darwin, is_linux

hiddenimports = [
    'torch',
    'torch._C',
    'torch.utils',
    'torch.cuda',
    'torch.nn',
    'torch.nn.functional',
]

# Don't try to collect torch binary files - they're too complex for cu124
# Just tell PyInstaller these modules exist
binaries = []
datas = []
