"""Recognize the dedicated F401 TIM2 update timer and its UIF handler."""

LIBRARY = 'timer-tick-f401'
RECIPE = '''CEN_TIM2_CR1_bit := 0; TIM2EN_bit := 1; CEN_TIM2_CR1_bit := 0;
TIM2_CNT := 0; TIM2_PSC := 84-1; TIM2_ARR := 20000; TIM2_CCR1 := 0;
UIE_TIM2_DIER_bit := 1; DIR_TIM2_CR1_bit := 0; ARPE_TIM2_CR1_bit := 1;
NVIC_IntEnable(IVT_INT_TIM2); CEN_TIM2_CR1_bit := 1;'''
FLAG = 'uif_tim2_sr_bit'
HELPERS = {'apcinitf401timer2tick', 'apcf401timer2hasupdate', 'apcclearf401timer2update'}
OWNED = {FLAG, 'cen_tim2_cr1_bit', 'tim2en_bit', 'tim2_cnt', 'tim2_psc', 'tim2_arr', 'tim2_ccr1',
         'uie_tim2_dier_bit', 'dir_tim2_cr1_bit', 'arpe_tim2_cr1_bit'} | HELPERS


def lower_timer_tick(tokens, path, libraries):
    if LIBRARY not in libraries:
        return []
    from .frontend import CompatibilityError, tokenize

    keys = [token.text.lower() for token in tokens]
    recipe = [t.text.lower() for t in tokenize(RECIPE) if t.kind != 'space']
    edits, covered = [], set()
    for i, key in enumerate(keys):
        if i in covered or key not in OWNED:
            continue
        if key == 'cen_tim2_cr1_bit' and keys[i:i+len(recipe)] == recipe and keys[max(0, i-1):i] in (['begin'], [';']):
            end = i+len(recipe)
            replacement = 'APCInitF401Timer2Tick()'
        elif key == FLAG and keys[max(0, i-1):i] == ['if'] and keys[i+1:i+2] == ['then']:
            end = i+2
            replacement = 'APCF401Timer2HasUpdate()'
        elif (key == FLAG and keys[i+1:i+3] == [':=', '0'] and keys[max(0, i-1):i] in (['begin'], [';'], ['then'])
              and keys[i+3:i+4] in ([';'], ['end'], ['else'])):
            end = i+4
            replacement = 'APCClearF401Timer2Update()'
        else:
            raise CompatibilityError(path, tokens[i], 'MP039', 'Expected the dedicated TIM2 update setup, UIF test, or write-zero clear')
        edits.append((tokens[i].start, tokens[i].end, replacement))
        edits.extend((token.start, token.end, '') for token in tokens[i+1:end-1])
        covered.update(range(i, end-1))
    return edits
