"""Give the archived GOZ-G2T LiDAR selection a valid buffer before the first packet."""

from .eth_mmio_f767 import pin_sources
from .goz_shuttle_supercycle import G2T_MODULES

FIX = 'goz-g2t-lidar-startup'
MODULES = {'g2t': G2T_MODULES['g2t'],
           'uetherlidardata': '1da18291b3ffca934c844dfd03aa5e478dd023f408761c7011467abfecace761'}


def fail(reason):
    raise ValueError(f'FIX001: {FIX} {reason}')


def plan(inputs, texts, edits):
    from .frontend import tokenize

    selected = pin_sources(inputs, texts, MODULES, fail)
    path, source = next((path, text) for path, text in zip(inputs, texts)
                        if str(path) == selected['uetherlidardata'])
    tokens = [token for token in tokenize(source, str(path))
              if token.kind not in ('comment', 'space')]
    keys = [token.text.lower() for token in tokens]
    signature = 'procedure lidarbufinit ; begin lidarbuffront . buftype :='.split()
    sites = [i for i in range(len(keys)) if keys[i:i+len(signature)] == signature]
    if len(sites) != 1:
        fail('requires the checked buffer initialization routine')
    offset = tokens[sites[0]+3].end
    edits.setdefault(path, []).append((offset, offset, '\n  LidarBuf := @LidarBufFront;'))
    return {'id': FIX, 'stage': 'frontend', 'version': 1, 'source': str(path),
            'sha256': MODULES['uetherlidardata'], 'modules': selected,
            'behavior': 'Initialize the LiDAR selection before checking for the first packet'}
