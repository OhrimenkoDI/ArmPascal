"""Read include inputs only within explicitly supplied source/include roots."""
from pathlib import Path
from .project import read_source


class IncludeResolver:
    def __init__(self,source_roots,include_dirs=()):
        self.search=[Path(p).resolve() for p in include_dirs]
        self.allowed=[Path(p).resolve() for p in source_roots]+self.search
        for root in self.allowed:
            if not root.is_dir():raise ValueError('PP005: Include root is not a directory: '+str(root))

    def __call__(self,current,name):
        resolved = self.resolve_path(current, name)
        return str(resolved), read_source(resolved)[0]

    def resolve_path(self, current, name):
        name=name.replace('\\','/')
        if ':' in name or name.startswith('/'):
            raise ValueError('Absolute include paths are not allowed: '+name)
        candidates=[Path(current).parent/name,*[root/name for root in self.search]]
        escaped=False
        for candidate in candidates:
            resolved=candidate.resolve()
            if not any(resolved.is_relative_to(root) for root in self.allowed):
                escaped=True;continue
            if resolved.is_file():return resolved
        raise ValueError(('Include escapes configured roots: ' if escaped else 'Include file not found: ')+name)
