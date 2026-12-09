"""Check the two fixed G2T ARP status stores in the pinned driver."""

from .with_scopes import declared_named_labels


CAMERA_FLAGS = {'front':16,'back':18}


def verified_arp_stores(module, bindings, defining_units):
    if module.name!='drv_ethernet' or not module.is_unit:
        return frozenset()
    keys = module.keys
    if declared_named_labels(module.tokens,keys)!={'jump_err'}:
        return frozenset()
    with_starts = [i for i,key in enumerate(keys) if key=='with']
    if len(with_starts)!=1 or keys[with_starts[0]:with_starts[0]+4]!=['with','eth_connect_dsp','do','begin']:
        return frozenset()
    expected = frozenset(f'scam{camera}makisok' for camera in CAMERA_FLAGS)
    if bindings.keys()!=expected:
        return frozenset()
    for camera,bit in CAMERA_FLAGS.items():
        name = f'scam{camera}makisok'
        binding, owner = bindings[name], defining_units[name]
        if (owner.name!='uperf' or binding.register!='MAINSTATUS' or binding.address!=0x2000F000
                or binding.bit!=bit or binding.ram_width!=32 or not binding.public):
            return frozenset()
        before = (f'if issame_ip ( pkts . warp . senderipaddress , ccam{camera}ip ) then begin '
                  f'eth_connect_cam{camera} . remotemak := pkts . warp . sendermacaddress ;').split()
        after = (f'{name} := 1 ; eth_connect_cam{camera} . time0 := 10 ; end ;').split()
        sites = [i for i,key in enumerate(keys) if key==name]
        if len(sites)!=1:
            return frozenset()
        position, = sites
        routine = next((i for i in range(position-1,0,-1) if keys[i] in ('procedure','function')),None)
        if (routine is None or keys[routine:routine+2]!=['procedure','arp_process']
                or keys[position-len(before):position+len(after)]!=before+after):
            return frozenset()
    return expected
