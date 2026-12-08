"""Recognize the legacy paired TI1 external-clock initialization and CNT reads."""

LIBRARY = 'timer-input-f401'
RECIPE = '''
GPIO_Alternate_Function_Enable(@_GPIO_MODULE_TIM1_CH1_PA8);
GPIO_Alternate_Function_Enable(@_GPIO_MODULE_TIM5_CH1_PA0);
TIM1_CR1.CEN := 0; TIM1EN_bit := 1;
TIM5_CR1.CEN := 0; TIM5EN_bit := 1;
CC2S1_TIM1_CCMR1_Input_bit := 1; CC2S0_TIM1_CCMR1_Input_bit := 0;
CC2S1_TIM5_CCMR1_Input_bit := 1; CC2S0_TIM5_CCMR1_Input_bit := 0;
TIM1_CCER.CC1P := 0; TIM1_CCER.CC1NP := 0;
TIM5_CCER.CC1P := 0; TIM5_CCER.CC1NP := 0;
TIM1_SMCR.SMS2 := 1; TIM1_SMCR.SMS1 := 1; TIM1_SMCR.SMS0 := 1;
TIM5_SMCR.SMS2 := 1; TIM5_SMCR.SMS1 := 1; TIM5_SMCR.SMS0 := 1;
TIM1_SMCR.TS2 := 1; TIM1_SMCR.TS1 := 0; TIM1_SMCR.TS0 := 1;
TIM5_SMCR.TS2 := 1; TIM5_SMCR.TS1 := 0; TIM5_SMCR.TS0 := 1;
TIM1_CNT := 0; TIM1_PSC := 1-1; TIM1_ARR := 0xFFFF;
TIM5_CNT := 0; TIM5_PSC := 1-1; TIM5_ARR := 0xFFFF;
TIM1_CR1.CEN := 1; TIM5_CR1.CEN := 1;
'''
PINS = {'_gpio_module_tim1_ch1_pa8', '_gpio_module_tim5_ch1_pa0'}
COUNTERS = {'tim1_cnt': 'APCReadTimer1Count', 'tim5_cnt': 'APCReadTimer5Count'}
HELPERS = {'apcinitexternalpulseinputs', *(name.lower() for name in COUNTERS.values())}
REGISTERS = set(COUNTERS) | {f'tim{timer}_{register}' for timer in (1, 5) for register in
                            ('cr1', 'cr2', 'smcr', 'dier', 'sr', 'egr', 'ccmr1', 'ccer', 'psc', 'arr', 'bdtr')}
ALIASES = {f'tim{timer}en_bit' for timer in (1, 5)} | {
    f'cc2s{bit}_tim{timer}_ccmr1_input_bit' for timer in (1, 5) for bit in (0, 1)}
OWNED = PINS | REGISTERS | ALIASES | HELPERS


def lower_timer_inputs(tokens, path, libraries):
    if LIBRARY not in libraries:
        return []
    from .frontend import CompatibilityError, tokenize

    def key(token):
        text = token.text.lower()
        return '$' + text[2:] if token.kind == 'hex' and text.startswith('0x') else text

    keys = [key(t) for t in tokens]
    recipe = [key(t) for t in tokenize(RECIPE) if t.kind not in {'space', 'comment'}]
    edits, covered = [], set()
    for i, name in enumerate(keys):
        if i in covered or name != 'gpio_alternate_function_enable' or keys[i+2:i+3] != ['@'] or not PINS.intersection(keys[i+3:i+4]):
            continue
        end = i+len(recipe)
        if keys[i-1:i] != ['begin'] or keys[i:end] != recipe or keys[end:end+1] != ['end']:
            raise CompatibilityError(path, tokens[i], 'MP032', 'Expected the complete dedicated TIM1/TIM5 external-input sequence')
        edits.append((tokens[i].start, tokens[i].end, 'APCInitExternalPulseInputs'))
        edits.extend((token.start, token.end, '') for token in tokens[i+1:end-1])
        covered.update(range(i, end))

    for i, name in enumerate(keys):
        if i in covered or name not in OWNED:
            continue
        simple_read = (i >= 1 and keys[i-1] == ':=' and keys[i+1:i+2] in ([';'], ['end'], ['else'], ['until']))
        word_read = i >= 2 and keys[i-2:i] == ['word', '('] and keys[i+1:i+2] == [')']
        if name not in COUNTERS or not (simple_read or word_read) or keys[i+1:i+2] == [':=']:
            raise CompatibilityError(path, tokens[i], 'MP032', 'Timer input library supports only the dedicated initialization and direct CNT reads')
        edits.append((tokens[i].start, tokens[i].end, COUNTERS[name]+'()'))
    return edits
