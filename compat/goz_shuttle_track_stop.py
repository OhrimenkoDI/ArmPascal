"""Keep the verified stop decision on unordered Real32 values in GOZ-Shuttle."""

from .eth_mmio_f767 import pin_sources
from .goz_shuttle_primitive_with import MODULES as SHUTTLE_MODULES, TARGET


FIX = 'goz-shuttle-track-stop'
SOURCE = 'utrack'
SHA256 = SHUTTLE_MODULES[SOURCE]
HEADER = 'function trackfind : boolean ; begin'.split()
PREDICATE = ('( pot < 0.001 ) or ( trst . distp0tofinish < 0.001 ) or '
             '( ( trst . distp0tofinish < 0.05 ) and ( olddubflag = 1 ) '
             'and ( timerdubflag >= 200 div 20 ) )').split()
LOCALS = ('APCTrackPotLow', 'APCTrackDistanceLow', 'APCTrackDistanceNear',
          'APCTrackFlagSet', 'APCTrackTimerReady')
GENERATED_NAMES = {name.casefold() for name in (*LOCALS, 'TAPCTrackFloatBits', 'APCTrackUnorderedBelow')}
REAL_COMPARE = """
type TAPCTrackFloatBits = record
  case Boolean of False: (Scalar: System.Single); True: (Bits: System.LongWord);
end;
function APCTrackUnorderedBelow(Value, Limit: System.Single): System.LongWord;
var Raw: TAPCTrackFloatBits;
begin
  Raw.Scalar := Value;
  Result := System.LongWord(Value < Limit) or System.LongWord((Raw.Bits and $7FFFFFFF) > $7F800000);
end;

"""


def fail(reason):
    raise ValueError(f'FIX001: {FIX} {reason}')


def plan(inputs, sources):
    owned = pin_sources(inputs, sources, {SOURCE:SHA256}, fail)
    return {'id':FIX, 'version':1, 'source':owned[SOURCE], 'sha256':SHA256, 'stage':'frontend',
            'behavior':'Preserve the measured stop on unordered Real32 comparisons and the eager input reads'}


def source_for_target(applied, target):
    row = next((row for row in applied if row['id']==FIX), None)
    if row is None:
        return None
    if target!=TARGET:
        fail(f'requires {TARGET}')
    return row['source']


def stop_edits(module, first, last, flag, timer, fail_at):
    keys, tokens = module.keys, module.tokens
    header = [i for i in range(first) if keys[i:i+len(HEADER)]==HEADER and not module.public(i)]
    if len(header)!=1 or keys[first-2:first]!=[';','if'] or keys[first:last]!=PREDICATE:
        fail_at(first, 'TrackFind stop requires the exact verified condition and scope')
    if keys[last:last+12]!=['then','begin','speedvzad',':=','0.0',';','trst','.','primcount',':=','0',';']:
        fail_at(first, 'TrackFind stop requires the verified zero speed and counter stores')
    start, = header
    locals_code = 'var '+', '.join(LOCALS)+': System.LongWord;\n'
    replacement = f"""APCTrackPotLow := APCTrackUnorderedBelow(pot, System.Single(0.001));
  APCTrackDistanceLow := APCTrackUnorderedBelow(TrSt.DistP0ToFinish, System.Single(0.001));
  APCTrackDistanceNear := APCTrackUnorderedBelow(TrSt.DistP0ToFinish, System.Single(0.05));
  APCTrackFlagSet := System.LongWord(({flag}) = 1);
  APCTrackTimerReady := System.LongWord({timer} >= 10);
  if ((APCTrackPotLow or APCTrackDistanceLow or
      (APCTrackDistanceNear and APCTrackFlagSet and APCTrackTimerReady)) <> 0)"""
    helper_at = tokens[start].start
    locals_at = tokens[start+len(HEADER)-1].start
    return [(helper_at, helper_at, REAL_COMPARE), (locals_at, locals_at, locals_code),
            (tokens[first-1].start, tokens[last-1].end, replacement)]




def scalar_edits(tokens):
    keys=[token.text.lower() for token in tokens]
    calls=[i for i in range(len(keys)) if keys[i:i+8]==['mhextowordhl','(','str',',','s',',','er',')']]
    if not calls:
        return []
    declaration='er : short ; s : dword ; index : word ; begin result := 0 ; s := 6 ;'.split()
    declarations=[i for i in range(len(keys)) if keys[i:i+len(declaration)]==declaration]
    if len(calls)!=2 or len(declarations)!=1 or declarations[0]>=calls[0]:
        fail('requires a single parser position and both verified Word references')
    cursor=tokens[declarations[0]+6]
    edits=[(cursor.start,cursor.end,'Word')]
    expressions=(
        (6,'trst . distp0tofinish'),(7,'trst . distp0tostart'),(8,'kspeed'),
        (9,'kszam'),(14,'pot'),(10,'lastk'),(11,'lastko'),(12,'lastk'),
        (13,'speedvzad'),(18,'vsr'),
    )
    for channel,expression in expressions:
        pattern=f'pgadddata ( {channel} , {expression} * 100 ) ;'.split()
        sites=[i for i in range(len(keys)) if keys[i:i+len(pattern)]==pattern]
        if len(sites)!=1:
            fail('requires the exact PowerGraph binary32 conversion')
        i,=sites
        value=''.join(tokens[j].text for j in range(i+4,i+len(pattern)-4))
        code=f'System.SmallInt(APCGozWindowReal.LegacyF32ToInt32(System.Single({value})*System.Single(100)))'
        edits.append((tokens[i+4].start,tokens[i+len(pattern)-3].end,code))
    return edits
