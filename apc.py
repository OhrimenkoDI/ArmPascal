"""ARM Pascal compatibility CLI: inspect or build the tested compatibility subset."""
from pathlib import Path
import argparse
import importlib.util
import json
import os
import re
import sys
from compat.frontend import translate, compiler_location, CompatibilityError
from compat.strings import project_symbols
from compat.project import build_inputs, check_excluded_sources, inspect_project, read_source

ROOT = Path(__file__).resolve().parent


def fix_message(fix):
    digest = fix['sha256']
    if isinstance(digest, dict):
        digest = json.dumps(digest, sort_keys=True, ensure_ascii=True)
    return 'Applied explicit source fix: '+fix['id']+' ('+digest+')'


def backend():
    spec = importlib.util.spec_from_file_location('arm_backend', ROOT/'vscode-arm-pascal/backend/arm_pascal.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def build(main, units, output, profile, *, rtl_profile='compact', fixes=(), target=None, defines=(),
          defines_files=(), include_dirs=(), libraries=(), legacy_cli_scope=False, exclude_units=(), mparm=None, extra_plds=(),
          fpu='auto', dtcm_layout=None, optimize_size=False, goz_g2t_legacy_fpscr=False, legacy_fpscr=False,
          g030_eabi=None):
    if rtl_profile not in ('compact', 'full'):
        raise ValueError('RTL profile must be compact or full')
    libraries=tuple(libraries)
    inputs = [Path(p).resolve() for p in [main, *units]]
    output = Path(output).resolve()
    allowed = ROOT/'build'
    if not output.is_relative_to(allowed) or output == allowed:
        raise ValueError('Compatibility build output must be a subdirectory of this repository/build')
    if any(p.is_relative_to(output) for p in inputs):
        raise ValueError('Input files must not be in the output directory')
    manifest = inputs[0] if inputs[0].suffix.casefold() == '.mppar' else None
    if exclude_units and manifest is None:
        raise ValueError('PROJ001: --exclude-unit requires a .mppar project')
    module = backend()
    with module.project_lock(output):
        module.clear_statistics(output)
        project = None
        selection = None
        if manifest is not None:
            (output/'build-result.json').unlink(missing_ok=True)
            cli_search = tuple(include_dirs)
            listed, flags, include_dirs, project = build_inputs(manifest, exclude_units, cli_search)
            if mparm is not None:
                from compat.mparm import ProjectSelection
                selection = ProjectSelection(cli_search, tuple(flags), tuple(extra_plds))
            if mparm is not None and mparm['projectSha256'] != project['sha256']:
                raise ValueError('MPARM001: The .mppar changed between command validation and compilation')
            if mparm and mparm.get('sourcePathChecks'):
                from compat.mparm import check_positional_paths
                check_positional_paths(mparm['sourcePathChecks'], listed)
            if mparm and mparm.get('vendorUnits'):
                from compat.mparm import check_unit_sources
                check_unit_sources(mparm['vendorUnits'], project, listed)
                inputs = [inputs[0], *(path for path in inputs[1:] if path not in listed[1:])]
            elif project['excludedUnits'] and len(inputs) > 1:
                check_excluded_sources(project, inputs[1:])
            project['additionalSources'] = [str(path) for path in inputs[1:]]
            inputs = [*listed, *inputs[1:]]
            if any(path.is_relative_to(output) for path in inputs):
                raise ValueError('Input files must not be in the output directory')
            defines_files = tuple(dict.fromkeys([*flags, *(Path(p).resolve() for p in defines_files)]))
            target = project['device'] if target is None else target
            legacy_cli_scope = True
        target = 'STM32G030F6' if target is None else target
        return build_locked(inputs, output, profile, module, rtl_profile, fixes, target, defines, defines_files,
                            include_dirs, libraries, legacy_cli_scope, project, mparm, fpu, dtcm_layout, optimize_size,
                            goz_g2t_legacy_fpscr, legacy_fpscr, selection=selection, g030_eabi=g030_eabi)


def _read_input(path, records):
    text, encoding = read_source(path)
    if records is not None:
        from compat.project import sha256
        # Both supported encodings round-trip, including the UTF-8 BOM and CRLF.
        # Hash the actual translation input, before any edits or preprocessing.
        records.append({'path': str(path), 'sha256': sha256(text.encode(encoding))})
    return text


def build_locked(inputs, output, profile, module, rtl_profile, fixes, target, defines, defines_files,
                 include_dirs, libraries=(), legacy_cli_scope=False, project=None, mparm=None, fpu='auto',
                 dtcm_layout=None, optimize_size=False, goz_g2t_legacy_fpscr=False, legacy_fpscr=False,
                 selection=None, g030_eabi=None):
    marker = output/'build-result.json'
    marker.unlink(missing_ok=True)
    public_check = mparm and any('publicContract' in row for row in mparm.get('vendorUnits', ()))
    if public_check:
        from compat.public_contracts import check_build
        check_build(mparm, project, selection)
    from compat.targets import get_target, select_fpu
    selected = get_target(target)
    eabi = None
    if g030_eabi is not None:
        from compat.g030_eabi import EabiBuild
        eabi = EabiBuild(g030_eabi,selected.name,rtl_profile,output,module)
    from compat.armbuild import build as target_build, optimization_flags
    optimizer = optimization_flags(selected.name, profile, optimize_size)
    from compat.h743_legacy_clock import verify as verify_h743_legacy_clock
    verify_h743_legacy_clock(fixes, selected.name, libraries)
    from compat.h743_legacy_double import verify as verify_h743_legacy_double
    verify_h743_legacy_double(fixes, selected.name)
    from compat.h743_legacy_dmamux import verify as verify_h743_legacy_dmamux
    verify_h743_legacy_dmamux(fixes, selected.name, libraries)
    from compat.libraries import resolve_libraries
    library_plan=resolve_libraries(libraries,selected.name)
    if rtl_profile == 'full' and selected.name != 'STM32G030F6':
        raise ValueError('TARGET001: Full RTL is currently built only for STM32G030F6')
    generated = output/'generated'
    maps = {}
    translated = []
    # Validate all inputs before publishing generated files.
    source_records = [] if mparm is not None else None
    source_texts = [_read_input(source, source_records) for source in inputs]
    from compat.fixes import prepare_fixed_sources
    source_texts, fix_edits, applied_fixes = prepare_fixed_sources(inputs, source_texts, fixes)
    from compat.aero15t_dtcm import (PROFILE as AERO_DTCM_PROFILE, MAINVAR_SHA256,
                                    normalize_separator as normalize_aero_separator, verify_project as verify_aero_dtcm)
    if dtcm_layout==AERO_DTCM_PROFILE:
        from compat.corpus import sha as source_sha
        for index,path in enumerate(inputs):
            if path.name.casefold()=='umainvar.mpas' and source_sha(path)==MAINVAR_SHA256:
                source_texts[index] = normalize_aero_separator(source_texts[index])
                applied_fixes.append({'id':'aero15t-type-delimiter','version':1,'stage':'before-preprocess',
                                      'source':str(path),'sha256':MAINVAR_SHA256,
                                      'behavior':'Terminate the archived tArBlockDATA declaration'})
    from compat.goz_window_hal_scalar_constants import source_for_target as hal_scalar_source_for_target
    hal_scalar_source = hal_scalar_source_for_target(applied_fixes,selected.name)
    from compat.goz_window_hal_rcc import source_for_target as hal_rcc_source_for_target
    hal_rcc_source = hal_rcc_source_for_target(applied_fixes,selected.name)
    from compat.goz_window_hal_word_pointers import source_for_target as hal_words_source_for_target
    hal_words_source = hal_words_source_for_target(applied_fixes,selected.name)
    from compat.goz_window_hal_dac_scb import source_for_target as hal_dac_scb_source_for_target
    hal_dac_scb_source = hal_dac_scb_source_for_target(applied_fixes,selected.name)
    from compat.goz_window_ether_constants import source_for_target as ether_constants_source_for_target
    ether_constants_source = ether_constants_source_for_target(applied_fixes,selected.name)
    from compat.goz_window_ether_casts import source_for_target as ether_casts_source_for_target
    ether_casts_sources = ether_casts_source_for_target(applied_fixes,selected.name)
    from compat.goz_window_device_sfr import roles_for_target as goz_sfr_roles_for_target
    goz_sfr_roles = goz_sfr_roles_for_target(applied_fixes,selected.name)
    from compat.preprocessor import normalize_flags, flags_from_pld, preprocess, public_info, source_location, remap_error
    from compat.includes import IncludeResolver
    from compat.device_flags import predefined_flags,KNOWN_PREDEFINED
    from compat.rtl import sha
    automatic_flags=predefined_flags(selected.name)
    flags=normalize_flags(defines)|automatic_flags
    flag_files=[]
    for file in defines_files:
        file=Path(file).resolve()
        flags.update(flags_from_pld(_read_input(file, flag_files), str(file)))
    if mparm is not None:
        from compat.mparm import ActiveIncludes, verify_resolved_inputs
        mparm['resolvedInputs'] = {'sources': source_records, 'definesFiles': flag_files}
        verify_resolved_inputs(mparm, project, selection)
    from compat.goz_window_io import verify as verify_goz_window_io
    verify_goz_window_io(applied_fixes,libraries,selected.name,flags)
    from compat.goz_window_commands import verify_build as verify_goz_window_commands
    verify_goz_window_commands(applied_fixes,libraries,selected.name,flags,project)
    source_roots = {p.parent for p in inputs}
    resolver = IncludeResolver(source_roots, include_dirs)
    loader = ActiveIncludes(resolver, _read_input, mparm) if mparm is not None else resolver
    prepared=[preprocess(text,str(source),flags,include_loader=loader,known_flags=KNOWN_PREDEFINED) for source,text in zip(inputs,source_texts)]
    if mparm is not None:
        loader.bind_locations(prepared)
        search = selection.verify(project) if selection is not None and loader.rows else None
        loader.verify(source_roots=source_roots, search=search)
    from compat.adxl_gpio_f401 import source_for_target as adxl_gpio_source_for_target
    adxl_gpio_source = adxl_gpio_source_for_target(applied_fixes, selected.name)
    fpu = select_fpu(selected, fpu, (directive for _, info in prepared for directive in info.get('fpuDirectives', ())))
    if 'legacy-atan2-h743' in libraries and fpu!='VFPV3_D16':
        raise ValueError('LIB001: legacy-atan2-h743 requires the STM32H743VI hardware FPU')
    from compat.aero15t_real_to_int import verify_target as verify_aero_real_to_int
    verify_aero_real_to_int(applied_fixes, selected.name, fpu)
    from compat.aero15t_can_cycle import verify_target as verify_aero_can_cycle
    verify_aero_can_cycle(applied_fixes, selected.name, fpu)
    from compat.goz_shuttle_legacy_trig import verify_target as verify_shuttle_trig
    verify_shuttle_trig(applied_fixes, selected.name, fpu, dtcm_layout)
    from compat.startup_fpscr import startup_fpscr_bits
    startup_fpscr_bits(selected.name,fpu,dtcm_layout,legacy_fpscr=legacy_fpscr,
                       goz_g2t_legacy_fpscr=goz_g2t_legacy_fpscr)
    from compat.goz_shuttle_ramp_with import FIX as SHUTTLE_RAMP_FIX, apply_project as apply_shuttle_ramp
    prepared=apply_shuttle_ramp(prepared,inputs,applied_fixes,selected.name)
    from compat.roket_i2c4_bdma import apply_project as apply_roket_bdma
    prepared=apply_roket_bdma(prepared,inputs,applied_fixes,selected.name)
    from compat.roket_d2_dma import apply_project as apply_roket_d2
    prepared=apply_roket_d2(prepared,inputs,applied_fixes,selected.name)
    from compat.roket_sd_idma import apply_project as apply_roket_sd_idma
    prepared=apply_roket_sd_idma(prepared,inputs,applied_fixes,selected.name)
    from compat.goz_shuttle_display import prepare_project as prepare_shuttle_display
    prepared=prepare_shuttle_display(prepared,inputs,applied_fixes)
    from compat.goz_shuttle_cam_with import apply_project as apply_shuttle_cam
    prepared=apply_shuttle_cam(prepared,inputs,applied_fixes,selected.name)
    from compat.goz_f767_prefix import apply_project as apply_f767_prefix
    prepared=apply_f767_prefix(prepared,inputs,applied_fixes,selected.name,dtcm_layout)
    from compat.aero15t_real_declarations import apply_project as apply_aero_real_declarations
    prepared=apply_aero_real_declarations(prepared,inputs,applied_fixes,selected.name)
    from compat.legacy_f767_powergraph import prepare_project as prepare_f767_powergraph
    prepared=prepare_f767_powergraph(prepared,inputs,applied_fixes,selected.name)
    from compat.goz_f767_eeprom_regs import apply_project as apply_f767_eeprom_regs
    prepared=apply_f767_eeprom_regs(prepared,inputs,applied_fixes,selected.name,libraries)
    from compat.goz_g2t_can_drive import apply_project as apply_g2t_can_drive
    prepared=apply_g2t_can_drive(prepared,inputs,applied_fixes,selected.name,dtcm_layout)
    from compat.goz_g2t_drive_odometry import apply_project as apply_g2t_odometry
    prepared=apply_g2t_odometry(prepared,inputs,applied_fixes,selected.name,dtcm_layout)
    from compat.goz_g2t_display import apply_project as apply_g2t_display
    prepared=apply_g2t_display(prepared,inputs,applied_fixes,selected.name,dtcm_layout)
    from compat.preprocessor import replace_mapped_text
    from compat.scoped_string_storage import rename_disjoint_string_locals
    for index, (text, info) in enumerate(prepared):
        scoped_edits = rename_disjoint_string_locals(text, str(inputs[index]))
        if scoped_edits:
            prepared[index] = replace_mapped_text(info, scoped_edits)
    source_texts=[text for text,info in prepared]
    source_indices = {str(source): index for index, source in enumerate(inputs)}

    def raise_source_error(exc):
        index = source_indices.get(exc.path)
        if index is None:
            raise exc
        raise remap_error(exc, prepared[index][1]) from exc
    try:
        if mparm and mparm.get('extraUnits'):
            from compat.mparm import check_unit_declarations
            check_unit_declarations(mparm['extraUnits'], inputs, source_texts)
        if mparm and mparm.get('vendorUnits'):
            from compat.mparm import check_unit_declarations
            check_unit_declarations(mparm['vendorUnits'], inputs, source_texts)
            if any('externalContract' in row for row in mparm['vendorUnits']):
                from compat.external_contracts import validate_contracts
                validate_contracts(mparm['vendorUnits'], inputs, source_texts, flags, KNOWN_PREDEFINED)
        if legacy_cli_scope:
            from compat.project_scope import plan_imports
            from compat.preprocessor import insert_mapped_text
            offset, addition, implicit_units = plan_imports(source_texts, inputs)
            if addition:
                prepared[0] = insert_mapped_text(prepared[0][1], offset, addition)
                source_texts[0] = prepared[0][0]
        from compat.interrupts import InterruptProject
        interrupt_plan=InterruptProject(source_texts,inputs,selected.name)
        from compat.callback_project import CallbackProject
        callbacks = CallbackProject(source_texts, inputs)
        from compat.string_project import StringProject
        string_storage = StringProject(source_texts, inputs)
        routines, strings, string_types, record_types, char_types = project_symbols(source_texts, paths=inputs, with_char_types=True)
    except CompatibilityError as exc:
        raise_source_error(exc)
    from compat.eth_mmio_f767 import verify_project as verify_eth_mmio
    eth_mmio_roles = verify_eth_mmio(inputs, source_texts, applied_fixes, selected.name)
    from compat.dwt_sfr_f767 import verify_project as verify_dwt_sfr
    dwt_sfr_source = verify_dwt_sfr(inputs, source_texts, applied_fixes, selected.name)
    from compat.scb_cache_sfr_f767 import verify_project as verify_scb_sfr
    scb_sfr_source = verify_scb_sfr(inputs, source_texts, applied_fixes, selected.name)
    from compat.gpio_mmio_f767 import verify_project as verify_gpio_mmio
    gpio_mmio_roles = verify_gpio_mmio(inputs, source_texts, applied_fixes, selected.name)
    from compat.delay_cycle_f767 import verify_project as verify_delay_cycle
    delay_cycle_source = verify_delay_cycle(inputs, source_texts, applied_fixes, selected.name)
    from compat.sqrt_f4_f767 import verify_project as verify_sqrt_f4
    sqrt_f4_source = verify_sqrt_f4(inputs, source_texts, applied_fixes, selected.name, fpu)
    from compat.goz_window_compile_with import verify_project as verify_indexed_with
    from compat.goz_shuttle_primitive_with import verify_project as verify_shuttle_with
    from compat.goz_shuttle_track_stop import source_for_target as shuttle_track_stop_source
    stop_source = shuttle_track_stop_source(applied_fixes, selected.name)
    from compat.goz_g2t_primitive_with import verify_project as verify_g2t_with
    indexed_with = verify_indexed_with(string_storage.modules, applied_fixes, selected.name)
    indexed_with.update(verify_shuttle_with(string_storage.modules, applied_fixes, selected.name))
    indexed_with.update(verify_g2t_with(string_storage.modules, applied_fixes, selected.name))
    g2t_manual_source=next((row['modules']['umanuale'] for row in applied_fixes
                            if row['id']=='goz-g2t-indexed-word-bytes'),None)
    if g2t_manual_source is not None:
        indexed_with[g2t_manual_source]={}
    from compat.goz_shuttle_pwm_predicate import verify_project as verify_shuttle_pwm
    indexed_with.update(verify_shuttle_pwm(string_storage.modules,applied_fixes,selected.name))
    for fix in applied_fixes:
        if fix['id']==SHUTTLE_RAMP_FIX:
            indexed_with[fix['source']]={}
    from compat.goz_window_strtofloat import source_for_target as strtofloat_source_for_target
    strtofloat_source = strtofloat_source_for_target(applied_fixes,selected.name,fpu)
    from compat.goz_shuttle_dtcm import PROFILE as SHUTTLE_DTCM_PROFILE, verify_project as verify_shuttle_dtcm
    from compat.goz_g2t_dtcm import PROFILE as G2T_DTCM_PROFILE, verify_project as verify_g2t_dtcm
    if dtcm_layout==AERO_DTCM_PROFILE:
        dtcm_owner = verify_aero_dtcm(selected.name,string_storage.modules)
    elif dtcm_layout==G2T_DTCM_PROFILE:
        dtcm_owner = verify_g2t_dtcm(selected.name,string_storage.modules)
    else:
        dtcm_owner = verify_shuttle_dtcm(dtcm_layout,selected.name,string_storage.modules)
    from compat.goz_window_vector_real import source_for_target as vector_real_source_for_target
    vector_real_source = vector_real_source_for_target(applied_fixes,selected.name,fpu)
    from compat.goz_shuttle_drive_real import source_for_target as shuttle_drive_real_source_for_target
    shuttle_drive_real_source = shuttle_drive_real_source_for_target(applied_fixes,selected.name,fpu)
    from compat.goz_shuttle_display import source_for_target as shuttle_display_source_for_target
    shuttle_display_sources = shuttle_display_source_for_target(applied_fixes,selected.name,dtcm_layout) or {}
    from compat.goz_window_uart5_rx import source_for_target as uart5_rx_source_for_target
    uart5_rx_source = uart5_rx_source_for_target(applied_fixes,selected.name,dtcm_layout)
    from compat.goz_window_legacy_math import source_for_target as angle_source_for_target
    angle_source = angle_source_for_target(applied_fixes,selected.name,fpu)
    from compat.preprocessor import map_source_edits
    g2t_display_source=next((row['source'] for row in applied_fixes if row['id']=='goz-g2t-monitor-display'),None)
    g2t_cam_source=next((row['source'] for row in applied_fixes if row['id']=='goz-g2t-cam-with'),None)
    from compat.goz_g2t_drive_odometry import REAL_MODULES as G2T_ODOMETRY_REAL_MODULES
    g2t_real_sources={row['modules'][name] for row in applied_fixes
                      if row['id']=='goz-g2t-drive-odometry' for name in G2T_ODOMETRY_REAL_MODULES}
    g2t_real_sources.update(row['modules']['uethernetpultru'] for row in applied_fixes
                            if row['id']=='goz-g2t-indexed-word-bytes')
    for index, (source, text) in enumerate(zip(inputs, source_texts)):
        try:
            code, mapping = translate(text, str(source), project_routines=routines, project_strings=strings,
                                      project_string_types=string_types,
                                      project_records=record_types,
                                      project_char_types=char_types, project_callbacks=callbacks,
                                      project_string_storage=string_storage, project_interrupts=interrupt_plan,
                                      extra_edits=map_source_edits(prepared[index][1],str(source),fix_edits[source]) if source in fix_edits else (),
                                      target=selected.name, libraries=libraries,
                                      ethernet_mmio_role=eth_mmio_roles.get(str(source)),
                                      direct_adxl_gpio=str(source)==adxl_gpio_source,
                                      legacy_dwt_sfr=str(source)==dwt_sfr_source,
                                      legacy_scb_cache_sfr=str(source)==scb_sfr_source,
                                      gpio_mmio_role=gpio_mmio_roles.get(str(source)),
                                      legacy_delay_cycle=str(source)==delay_cycle_source,
                                      legacy_sqrt_f4=fpu if str(source)==sqrt_f4_source else None,
                                      approved_with=indexed_with.get(str(source)),
                                      goz_shuttle_track_stop=str(source)==stop_source,
                                      goz_window_strtofloat=str(source)==strtofloat_source,
                                      goz_window_vector_real=str(source)==vector_real_source,
                                      goz_shuttle_drive_real=str(source)==shuttle_drive_real_source,
                                      goz_shuttle_display=str(source) in (shuttle_display_sources.get('umitsubishi'),g2t_display_source),
                                      goz_g2t_real=str(source) in g2t_real_sources,
                                      goz_g2t_manual=str(source)==g2t_manual_source,
                                      goz_g2t_cam=str(source)==g2t_cam_source,
                                      goz_shuttle_jog_numeric=str(source) in (shuttle_display_sources.get('utranslate'),
                                                                             shuttle_display_sources.get('umaincycle')),
                                      goz_window_atan2=str(source)==angle_source,
                                      goz_window_hal_scalars=str(source)==hal_scalar_source,
                                      goz_window_hal_rcc=str(source)==hal_rcc_source,
                                      goz_window_hal_word_pointers=str(source)==hal_words_source,
                                      goz_window_hal_dac_scb=str(source)==hal_dac_scb_source,
                                      goz_window_ether_constants=str(source)==ether_constants_source,
                                      goz_window_ether_casts=ether_casts_sources.get(str(source)),
                                      goz_window_device_sfr=goz_sfr_roles.get(str(source)),
                                      goz_window_uart5_rx=str(source)==uart5_rx_source,
                                      dtcm_layout=dtcm_layout if str(source) == dtcm_owner else None,
                                      fixed_bit_record=(dtcm_owner,dtcm_layout,fpu) if dtcm_layout==AERO_DTCM_PROFILE else None,
                                      shuttle_fixed_sbits=dtcm_layout==SHUTTLE_DTCM_PROFILE,
                                      uart2_rx_dtcm_layout=dtcm_layout)
        except CompatibilityError as exc:
            raise_source_error(exc)
        mapping['preprocessor']=prepared[index][1]
        expected = 'program' if index == 0 else 'unit'
        if mapping['kind'] != expected:
            raise ValueError(f'{source}: expected {expected}, found {mapping["kind"]}')
        key = mapping['unit'].lower()
        if key in maps: raise ValueError(f'Duplicate Pascal module: {key}')
        dest = generated/(mapping['unit']+'.pas')
        maps[key] = mapping
        translated.append((dest, code, mapping))
    fixed_uart2_rx = sum(mapping.get('fixedUART2RxDMABuffer',False) for mapping in maps.values())
    if fixed_uart2_rx>1:
        raise ValueError('MP044: The PASCAL project can bind only one fixed USART2 RX DMA buffer')
    generated.mkdir(parents=True, exist_ok=True)
    # Only discard our generated Pascal/PPU files, never user sources.
    for old in generated.glob('*.pas'): old.unlink()
    for old in output.glob('*.ppu'): old.unlink()
    for dest, code, mapping in translated:
        dest.write_bytes(code.encode('utf-8'))
        dest.with_suffix('.map.json').write_text(json.dumps(mapping, ensure_ascii=False), encoding='utf-8')
    if any(mapping['requiresGPIO'] for _, _, mapping in translated):
        from compat.gpio import render_gpio_unit
        (generated/'APCGPIO.pas').write_bytes(render_gpio_unit(selected.name).encode('ascii'))
    if any(mapping['requiresSerialBits'] for _, _, mapping in translated):
        from compat.serial_bits import render_serial_unit
        (generated/'APCSerialBits.pas').write_bytes(render_serial_unit(selected.name).encode('ascii'))
        (generated/'ArmSerialBitsF401.pas').write_bytes((ROOT/'libraries/stm32/ArmSerialBitsF401.pas').read_bytes())
    if any(mapping['requiresRAMBits'] for _, _, mapping in translated):
        from compat.ram_bits import render_ram_bits_unit
        content = render_ram_bits_unit(selected.name, dtcm_layout=dtcm_layout, fpu=fpu)
        (generated/'APCRAMBits.pas').write_bytes(content.encode('ascii'))
    from compat.device_memory import f401_sfr, render_device_memory
    sfr_entries = f401_sfr(selected.name) if selected.name.startswith('STM32F401') else {}
    if any(mapping['requiresDeviceMemory'] for _, _, mapping in translated):
        (generated/'APCDeviceMemory.pas').write_bytes(render_device_memory(selected, sfr_entries))
    if goz_sfr_roles:
        from compat.goz_window_device_sfr import UNIT as GOZ_SFR_UNIT, render as render_goz_sfr
        (generated/(GOZ_SFR_UNIT+'.pas')).write_bytes(render_goz_sfr())
    from compat.uart2_rx_dma_f767 import LIBRARY as UART2_RX_LIBRARY, LAYOUT_DEFINES as UART2_LAYOUT_DEFINES
    from compat.h7_uart_dma_registers import LIBRARY as H7_UART_DMA_LIBRARY, render as render_h7_uart_dma
    from compat.h7_i2c_registers import LIBRARY as H7_I2C_LIBRARY, render as render_h7_i2c
    from compat.h7_timer_registers import LIBRARY as H7_TIMER_LIBRARY, render as render_h7_timer
    from compat.h743_exti import LIBRARY as H743_EXTI_LIBRARY, render as render_h743_exti
    from compat.h743_sdmmc import LIBRARY as H743_SDMMC_LIBRARY, render as render_h743_sdmmc
    from compat.h743_flash import LIBRARY as H743_FLASH_LIBRARY, render as render_h743_flash
    generators = {H743_FLASH_LIBRARY: render_h743_flash, H7_UART_DMA_LIBRARY: render_h7_uart_dma, H7_I2C_LIBRARY: render_h7_i2c,
                  H7_TIMER_LIBRARY: render_h7_timer, H743_EXTI_LIBRARY: render_h743_exti,
                  H743_SDMMC_LIBRARY: render_h743_sdmmc}
    for lib in library_plan:
        renderer = generators.get(lib.id)
        content = renderer() if renderer else lib.source.read_bytes()
        if lib.id == UART2_RX_LIBRARY and dtcm_layout in UART2_LAYOUT_DEFINES:
            directive = '{$define '+UART2_LAYOUT_DEFINES[dtcm_layout]+'}\r\n'
            content = directive.encode('ascii') + content
        if lib.id=='pwm-goz-f767' and dtcm_layout=='goz-g2t':
            content=b'{$define APC_G2T_ENCODER_PINS}\r\n'+content
        (generated/(lib.unit+'.pas')).write_bytes(content)
    from compat.compiler_identity import compiler_version, identify
    from compat.rtl import ensure_compact_rtl
    if eabi:
        rtl, compiler = eabi.units, eabi.compiler
    else:
        rtl = ensure_compact_rtl(module, selected.arch, fpu) if rtl_profile == 'compact' else ROOT/'fpc-arm/source/rtl/units/arm-embedded'
        compiler = ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'
    compact_rtl = rtl if rtl_profile == 'compact' else None
    identity = identify(compiler, compact_rtl, selected.arch, fpu)
    version = compiler_version(compiler)
    from compat.goz_window_startup_fp import FIX as goz_startup_fp_fix, LIBRARY as goz_startup_fp_library, verify_build as verify_goz_startup_fp
    if goz_startup_fp_fix in fixes or goz_startup_fp_library in libraries:
        verify_goz_startup_fp(ROOT, applied=applied_fixes, libraries=libraries, target=selected.name, fpu=fpu,
                              flags=flags-automatic_flags, project=project, rtl_fingerprint=identity.get('rtlFingerprint'))
    cfg = {'root': ROOT, 'name': translated[0][2]['unit'], 'source': translated[0][0],
           'output': output, 'compiler': compiler,
           'rtl': rtl, 'board': ROOT/'fpc-arm/board',
           'unitPaths': [generated, ROOT/'compat/runtime'], 'target':selected.name, 'fpu':fpu,
           'interruptBindings':interrupt_plan.report(), 'deferStatistics':True, 'deferResultPublication':True,
           'fixedDTCMRecord': any(mapping['fixedDTCMRecord'] for mapping in maps.values()),
           'fixedUART2RxDMABuffer': bool(fixed_uart2_rx),
           'fixedUART5RxDMABuffer': any(mapping['fixedUART5RxDMABuffer'] for mapping in maps.values()),
           'sramSections': sorted({region for mapping in maps.values() for region in mapping['sramSections']}),
           'firstAbsoluteDTCM': min((mapping['firstAbsoluteDTCM'] for mapping in maps.values()
                                    if mapping['firstAbsoluteDTCM'] is not None), default=None),
           'dtcmLayout': dtcm_layout, 'optimizeSize':optimize_size, 'gozG2TLegacyFPSCR':goz_g2t_legacy_fpscr,
           'legacyFPSCR':legacy_fpscr,
           'h743PowerStartup':'clock-hse25-h743' in libraries}
    def remap(message):
        def replace(match):
            key = Path(match[1]).stem.lower()
            if key not in maps: return match[0]
            mapping = maps[key]
            line, column = compiler_location(mapping, int(match[2]), int(match[3] or 1))
            source,line,column=source_location(mapping['preprocessor'],line,column)
            location = f'{line},{column}' if match[3] else str(line)
            return f"{source}({location})"
        return re.sub(r'^([^\r\n(]+)\((\d+)(?:,(\d+))?\)', replace, message, flags=re.M)
    from contextlib import redirect_stdout
    from io import StringIO
    # Hold the backend's success message until compiler and optional unit checks pass.
    messages = StringIO()
    link_backend = module
    if selected.name == 'STM32G030F6':
        from compat.g030_publication import G030Backend
        if eabi:
            # backend() creates a fresh module per build. No shared backend state.
            module.checked = eabi.checked
        link_backend = G030Backend(module)
    try:
        with redirect_stdout(messages):
            result = target_build(cfg, profile, link_backend)
    except RuntimeError as exc:
        raise RuntimeError(remap(str(exc))) from exc
    try:
        if eabi:
            result.update(eabi.finish(cfg))
        if identify(cfg['compiler'], compact_rtl, selected.arch, fpu) != identity:
            raise ValueError('TOOL003: Compiler or compact RTL identity changed during the build')
        if mparm is not None:
            search = verify_resolved_inputs(mparm, project, selection)
            loader.verify(source_roots=source_roots, search=search)
        if mparm and mparm.get('vendorUnits'):
            from compat.mparm import verify_unit_links
            assembly = (output / (cfg['name'] + '.disasm.txt')).read_text(encoding='ascii')
            verify_unit_links(mparm['vendorUnits'], inputs, translated, assembly)
        result['target'] = selected.name
        result['sourceFixes'] = applied_fixes
        if legacy_cli_scope:
            result['moduleScope'] = {'mode': 'legacy-cli', 'implicitMainUnits': implicit_units}
        if project is not None:
            result['legacyProject'] = project
        if mparm is not None:
            result['mparmInvocation'] = mparm
        result['preprocessing']={'flags':sorted(flags),'predefinedFlags':sorted(automatic_flags),'definesFiles':flag_files,
                                 'sources':{str(p):public_info(info) for p,(text,info) in zip(inputs,prepared)}}
        if public_check:
            result['publicContract'] = check_build(mparm, project, selection, marker=marker, pending=result)
    except (OSError, ValueError):
        marker.unlink(missing_ok=True)
        # Keep the new images for diagnosis without publishing the usual artifact names.
        from uuid import uuid4
        tag = uuid4().hex
        for suffix in ('.bin', '.hex', '.elf'):
            artifact = output / (cfg['name'] + suffix)
            if artifact.is_file():
                artifact.rename(output / f'{artifact.name}.{tag}.invalid')
        raise
    result.update(identity, compilerVersion=version)
    result['runtimeLibraries']=[{'id':lib.id,'unit':lib.unit,'source':str(lib.source),'sha256':sha(generated/(lib.unit+'.pas')),'contract':lib.contract} for lib in library_plan]
    result.setdefault('optimizationFlags', list(optimizer))
    result['rtlProfile'] = rtl_profile
    result['fpu'] = fpu
    for fix in applied_fixes:
        print(fix_message(fix), file=messages)

    def original_location(location):
        path = Path(location['path'])
        mapping = maps.get(path.stem.lower())
        if not mapping or path.parent.resolve() != generated.resolve():
            return location
        line, column = compiler_location(mapping, location['line'], 1)
        file, line, _ = source_location(mapping['preprocessor'], line, column)
        return {'path':file, 'line':line}

    sfr = sorted(({'name':name,'address':addr,'bytes':size} for name,(addr,size) in sfr_entries.items()),
                 key=lambda row:row['address'])
    with redirect_stdout(messages):
        module.publish_statistics(cfg,result,sfr=sfr,source_location=original_location)
    _publish_result(marker, result)
    print(messages.getvalue(), end='')
    return result


def _publish_result(marker, result):
    """Publish the complete JSON in one same-directory rename under the project lock."""
    from tempfile import NamedTemporaryFile
    payload = (json.dumps(result, indent=2) + '\n').encode()
    temporary = NamedTemporaryFile(dir=marker.parent, prefix='.result-', delete=False)
    path = Path(temporary.name)
    try:
        with temporary:
            temporary.write(payload)
        path.replace(marker)
    finally:
        path.unlink(missing_ok=True)


def _mparm_output_path(output):
    # build() accepts e.g. build/probes/../probes/debug. Collapse lexical
    # parent references only when the original path resolves to the same place.
    path = Path(os.path.normpath(output.absolute()))
    root = ROOT / 'build'
    if path == root or not path.is_relative_to(root) or output.resolve() != path:
        return None
    return path


def _mparm_result_stamp(output):
    """Snapshot an existing local output. An invalid command must never create a directory."""
    import stat
    try:
        output = _mparm_output_path(output)
        if output is None:
            return None
        stamp = []
        for name in ('build-result.json', '.build.lock'):
            path = output / name
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or path.resolve() != path:
                return None
            if name == '.build.lock' and info.st_size != 1:
                return None
            stamp.append((info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns))
        return stamp
    except (OSError, RuntimeError, ValueError):
        return None


def _retire_mparm_result(output, argv, previous):
    """Keep the original MPARM001 and preserve all artifacts, including the previous report."""
    from uuid import uuid4
    if previous is None:
        return
    # Parsing can stop before -N. Never guess which result to retire for ambiguous input.
    indices = [i for i, arg in enumerate(argv) if arg.upper().startswith('-N')]
    if len(indices) != 1:
        return
    index = indices[0]
    value = argv[index][2:] or (argv[index + 1] if index + 1 < len(argv) else '')
    if value.startswith('-'):
        return
    from compat.mparm import option_value
    try:
        # A malformed -N cannot establish ownership, even if an earlier option failed first.
        value = option_value('-N', value)
    except ValueError:
        return
    if Path(value).suffix.lower() != '.mppar':
        return
    original = output
    try:
        output = _mparm_output_path(original)
        if output is None:
            return
        marker = output / 'build-result.json'
        project = Path(value).resolve()
        if project.is_relative_to(output) or _mparm_result_stamp(original) != previous:
            return
        # Establish ownership before opening the backend lock in append mode.
        raw = marker.read_bytes()
        data = json.loads(raw)
        source = data['legacyProject']
        elf = Path(data['elf'])
        if (data['status'] != 'passed' or elf.parent != output or elf.suffix != '.elf'
                or Path(source['path']) != project or not re.fullmatch('[a-f0-9]{64}', source['sha256'])
                or data['mparmInvocation']['projectSha256'] != source['sha256']
                or not re.fullmatch('[a-f0-9]{64}', data['sha256'])
                or (output / '.build.lock').read_bytes() != b'0'):
            return
        with backend().project_lock(output):
            if _mparm_result_stamp(original) != previous or marker.read_bytes() != raw:
                return
            # The editor reads exactly build-result.json. A unique name keeps earlier reports intact.
            marker.rename(output / f'build-result.{uuid4().hex}.invalid')
    except (KeyError, TypeError, ValueError, RecursionError):
        return  # Unrecognised metadata does not establish ownership.
    except (OSError, RuntimeError) as exc:
        print(f'MPARM004: Previous build result left in place: {exc}', file=sys.stderr)


def _add_g030_eabi(command):
    command.add_argument('--g030-eabi', type=Path, nargs=2, action='append', metavar=('COMPILER','UNITS'),
                         help='Use a separate verified STM32G030F6 EABI compiler and compact RTL')


def _g030_eabi_pair(pairs, diagnostic):
    if pairs is None:
        return None
    if len(pairs) != 1:
        raise ValueError(f'{diagnostic}: Duplicate option --g030-eabi')
    # Bind once, so replay from another working directory selects the same pair.
    return tuple(path.resolve() for path in pairs[0])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    inspect = commands.add_parser('inspect', help='Read/copy a legacy project without building it')
    inspect.add_argument('project', type=Path)
    inspect.add_argument('--snapshot', type=Path, required=True)
    inspect.add_argument('--report', type=Path, required=True)
    compile_cmd = commands.add_parser('build', help='Compile the experimental compatibility subset for a supported ARM target')
    compile_cmd.add_argument('source', type=Path, help='Pascal program or legacy .mppar project')
    compile_cmd.add_argument('--unit', type=Path, action='append', default=[])
    _add_g030_eabi(compile_cmd)
    compile_cmd.add_argument('--exclude-unit', action='append', default=[],
                             help='Exclude the named [FILES] unit from a .mppar build (repeatable)')
    compile_cmd.add_argument('--legacy-cli-scope', action='store_true',
                             help='Expose the public interfaces of listed --unit sources in the main program')
    compile_cmd.add_argument('--output', type=Path, default=ROOT/'build/compat')
    compile_cmd.add_argument('--profile', choices=['debug', 'release'], default='debug')
    compile_cmd.add_argument('--optimize-size', action='store_true',
                             help='Choose verified size optimization flags for the selected Release target')
    compile_cmd.add_argument('--fpu', choices=('auto','soft','hardware'), default='auto',
                             help='Floating-point mode for the project (default: target hardware when available)')
    from compat.targets import TARGETS
    compile_cmd.add_argument('--target', choices=list(TARGETS),
                             help='Override the target declared by the project; default for a source is STM32G030F6')
    from compat.libraries import LIBRARY_IDS
    compile_cmd.add_argument('--library', choices=LIBRARY_IDS, action='append', default=[], help='Explicitly select an owned Pascal runtime library')
    compile_cmd.add_argument('--define', action='append', default=[], help='Project-wide conditional flag (repeatable)')
    compile_cmd.add_argument('--defines-file', type=Path, action='append', default=[], help='PLD flags file (read-only)')
    compile_cmd.add_argument('--include-dir', type=Path, action='append', default=[], help='Copied include search directory (repeatable)')
    compile_cmd.add_argument('--rtl-profile', choices=['compact', 'full'], default='compact',
                             help='compact: core RTL without resources; full: installed embedded RTL')
    from compat.aero15t_dtcm import PROFILE as AERO_DTCM_PROFILE
    from compat.goz_shuttle_dtcm import PROFILE as SHUTTLE_DTCM_PROFILE
    from compat.goz_g2t_dtcm import PROFILE as G2T_DTCM_PROFILE
    dtcm_layouts = (SHUTTLE_DTCM_PROFILE,AERO_DTCM_PROFILE,G2T_DTCM_PROFILE)
    compile_cmd.add_argument('--dtcm-layout', choices=dtcm_layouts,
                             help='Select a verified project DTCM layout')
    compile_cmd.add_argument('--legacy-fpscr', action='store_true',
                             help='Use mPARM round-toward-zero on STM32H7 or a verified F767 GOZ layout')
    compile_cmd.add_argument('--goz-g2t-legacy-fpscr', action='store_true',
                             help='Use GOZ-G2T mPARM rounding at hardware FPU startup')
    from compat.fixes import FIX_NAMES
    compile_cmd.add_argument('--fix', choices=FIX_NAMES, action='append', default=[],
                             help='Apply an explicit fix to the exact known source version')
    mparm_cmd = commands.add_parser('mparm', help='Build using legacy mPARM arguments after --')
    mparm_cmd.add_argument('--output', type=Path, default=ROOT/'build/compat')
    mparm_cmd.add_argument('--profile', choices=('debug', 'release'))
    _add_g030_eabi(mparm_cmd)
    mparm_cmd.add_argument('--optimize-size', action='store_true',
                           help='Choose verified size optimization flags for the selected Release target')
    mparm_cmd.add_argument('--fpu', choices=('auto','soft','hardware'), default='auto',
                           help='Floating-point mode for the project (default: target hardware when available)')
    mparm_cmd.add_argument('--dtcm-layout', choices=dtcm_layouts,
                           help='Select a verified project DTCM layout')
    mparm_cmd.add_argument('--legacy-fpscr', action='store_true',
                           help='Use mPARM round-toward-zero on STM32H7 or a verified F767 GOZ layout')
    mparm_cmd.add_argument('--goz-g2t-legacy-fpscr', action='store_true',
                           help='Use GOZ-G2T mPARM rounding at hardware FPU startup')
    mparm_cmd.add_argument('--library', choices=LIBRARY_IDS, action='append', default=[])
    mparm_cmd.add_argument('--unit', type=Path, action='append', default=[], metavar='PATH',
                           help='Add a Pascal dependency outside the manifest (repeatable, before --)')
    mparm_cmd.add_argument('--emcl-unit', action='append', default=[], metavar='NAME.emcl=PATH.mpas',
                           help='With --fpc-settings, require a linked call from the program to the Pascal substitute, directly or through source units')
    mparm_cmd.add_argument('--exclude-unit', action='append', default=[])
    mparm_cmd.add_argument('--expect-project-pld', action='append', default=[], metavar='INDEX=PATH',
                           help='Check replay of positional project PLDs against saved zero-based manifest indices and paths')
    mparm_cmd.add_argument('--external-contract', action='append', default=[], metavar='NAME.emcl=EXCLUDED.mpas',
                           help='Check public EXTERNAL declarations of an excluded unit against its --emcl-unit provider')
    mparm_cmd.add_argument('--public-routine', action='append', default=[], metavar='NAME',
                           help='Require this ordinary public routine and a linked call path before publication (repeatable)')
    mparm_cmd.add_argument('--all-public', action='store_true',
                           help='Require linked call paths to every ordinary public routine of the excluded unit')
    mparm_cmd.add_argument('--public-sha256', metavar='HASH',
                           help='Pin a previous public source contract with --public-routine or --all-public')
    mparm_cmd.add_argument('--fix', choices=FIX_NAMES, action='append', default=[])
    mparm_cmd.add_argument('--fpc-settings', action='store_true',
                           help='Use FPC settings and explicit runtime units in place of recognized vendor options and libraries. -UICD is omitted with a warning.')
    mparm_cmd.add_argument('legacy', nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    try:
        if args.command == 'inspect':
            snap = args.snapshot.resolve()
            report_file = args.report.resolve()
            if not snap.is_relative_to(ROOT/'legacy-snapshots'):
                raise ValueError('Snapshots must be inside repository/legacy-snapshots')
            if not report_file.is_relative_to(ROOT/'reports'):
                raise ValueError('Reports must be inside repository/reports')
            report = inspect_project(args.project, snap)
            report_file.parent.mkdir(parents=True, exist_ok=True)
            report_file.write_text(json.dumps(report, indent=2, ensure_ascii=False)+'\n', encoding='utf-8')
            print(f"{report['project']}: {report['sourceFiles']} source files; target {report['target']}")
        elif args.command == 'mparm':
            from compat.mparm import parse_mparm, record_driver_options
            legacy = args.legacy[1:] if args.legacy[:1] == ['--'] else args.legacy
            previous = _mparm_result_stamp(args.output)
            extra_plds = []
            try:
                args.g030_eabi = _g030_eabi_pair(args.g030_eabi, 'MPARM001')
                project, include_dirs, plds, info = parse_mparm(
                    legacy, fpc_settings=args.fpc_settings, exclude_units=args.exclude_unit,
                    expected_plds=args.expect_project_pld,
                    emcl_units=args.emcl_unit, extra_plds=extra_plds,
                    external_contracts=args.external_contract, output=args.output, units=args.unit,
                    public_routines=args.public_routine, all_public=args.all_public, public_sha256=args.public_sha256)
                # build() rejects nested inputs before taking its lock or clearing old results.
                # Route invalid replacement paths through the same safe retirement as parse errors.
                if info.get('vendorUnits'):
                    output = args.output.resolve()
                    for row in info['vendorUnits']:
                        if Path(row['source']).is_relative_to(output):
                            raise ValueError(f"MPARM001: Pascal replacement for {row['library']} "
                                             f"must be outside the output directory {output}: {row['source']}")
            except ValueError as exc:
                if str(exc).startswith('MPARM001:'):
                    _retire_mparm_result(args.output, legacy, previous)
                raise
            if '-UICD' in info.get('vendorOptionsOmitted', ()):
                print('MPARM003: -UICD omitted. MikroE hardware debugger mode has no FPC equivalent '
                      'in ArmPascal. This option does not define HW_DEBUG or select Debug.', file=sys.stderr)
            if info['vendorOptionsReplaced'] or info['vendorLibrariesReplaced']:
                print('MPARM002: FPC replaces: ' + ', '.join(info['vendorOptionsReplaced'] +
                                                             info['vendorLibrariesReplaced']), file=sys.stderr)
            profile = args.profile or ('debug' if '-DBG' in info['translatedFlags'] else 'release')
            record_driver_options(info, args, profile)
            replacements = info.get('vendorUnits', [])
            for replacement in replacements:
                print(f"MPARM005: Requested Pascal replacement for {replacement['library']}: "
                      f"{replacement['source']}. API equivalence is unverified.", file=sys.stderr)
            units = [Path(row['source']) for row in (*info.get('extraUnits', ()), *replacements)]
            result = build(project, units, args.output, profile, fixes=args.fix, include_dirs=include_dirs,
                           defines_files=plds, libraries=args.library, exclude_units=args.exclude_unit,
                           mparm=info, extra_plds=extra_plds, g030_eabi=args.g030_eabi,
                           fpu=args.fpu, dtcm_layout=args.dtcm_layout, optimize_size=args.optimize_size,
                           goz_g2t_legacy_fpscr=args.goz_g2t_legacy_fpscr, legacy_fpscr=args.legacy_fpscr)
            if '-MSF' not in info['translatedFlags']:
                print(json.dumps(result, indent=2))
        else:
            result = build(args.source, args.unit, args.output, args.profile,
                           rtl_profile=args.rtl_profile, fixes=args.fix, target=args.target,
                           g030_eabi=_g030_eabi_pair(args.g030_eabi, 'ABI001'),
                           defines=args.define, defines_files=args.defines_file, include_dirs=args.include_dir,
                           libraries=args.library, legacy_cli_scope=args.legacy_cli_scope, exclude_units=args.exclude_unit,
                           fpu=args.fpu, dtcm_layout=args.dtcm_layout, optimize_size=args.optimize_size,
                           goz_g2t_legacy_fpscr=args.goz_g2t_legacy_fpscr, legacy_fpscr=args.legacy_fpscr)
            print(json.dumps(result, indent=2))
    except (ValueError, RuntimeError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
