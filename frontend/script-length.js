// The script length is typed in minutes of voice and sent as words at the channel's own pace (user, 2 December 2026:
// «замість сценарій вказати довжина і хвилини… воно саме конвертує в кількість слів»). The pace comes from the
// channel's voiced episodes (backend/script_timing.words_per_minute). «30» is 30 minutes, «1:30» an hour and a half.
const SCRIPT_WORDS_MIN=200,SCRIPT_WORDS_MAX=15000,SCRIPT_WPM_FALLBACK=140;
function scriptPace(wpm){const value=Number(wpm);return value>0?value:SCRIPT_WPM_FALLBACK;}
function scriptMinutesText(words,wpm){
  const minutes=Math.max(1,Math.round(Number(words||0)/scriptPace(wpm)));
  return minutes>=60?`${Math.floor(minutes/60)}:${String(minutes%60).padStart(2,'0')}`:String(minutes);
}
function scriptMinutesParse(text){
  const value=String(text||'').trim().toLowerCase().replace(',', '.');
  let match=value.match(/^(\d+)\s*[:гh]\D*(\d{1,2})?\D*$/);   // 1:30, 1г30, 1 год 30, 1h30, 1г
  if(match)return Number(match[1])*60+Number(match[2]||0);
  match=value.match(/^(\d+(?:\.\d+)?)\s*(?:хв|мин|min|m)?\.?$/);
  return match?Number(match[1]):NaN;
}
function scriptWordsFromMinutes(text,wpm){
  const minutes=scriptMinutesParse(text);
  return minutes>0?Math.round(minutes*scriptPace(wpm)):NaN;
}
function scriptLengthLimits(wpm){
  return `від ${scriptMinutesText(SCRIPT_WORDS_MIN,wpm)} до ${scriptMinutesText(SCRIPT_WORDS_MAX,wpm)} хв`;
}
// the field: minutes in the input, the words it means under it
function scriptLengthInput(attrs,words,wpm){
  return `<input ${attrs} type="text" inputmode="numeric" autocomplete="off" placeholder="30 або 1:30" data-wpm="${scriptPace(wpm)}" value="${scriptMinutesText(words||2000,wpm)}"> хв <small class="script-length-words"></small>`;
}
function scriptLengthWords(input){return scriptWordsFromMinutes(input?.value,input?.dataset?.wpm);}
function scriptLengthValid(words){return Number.isInteger(words)&&words>=SCRIPT_WORDS_MIN&&words<=SCRIPT_WORDS_MAX;}
function scriptLengthSet(input,words,wpm){
  if(!input)return;
  if(wpm)input.dataset.wpm=scriptPace(wpm);
  if(words)input.value=scriptMinutesText(words,input.dataset.wpm);
  scriptLengthHint(input);
}
function scriptLengthHint(input){
  const hint=input?.parentElement?.querySelector('.script-length-words');if(!hint)return;
  const words=scriptLengthWords(input);
  hint.textContent=scriptLengthValid(words)?`≈ ${words.toLocaleString('uk-UA')} слів`:`${scriptLengthLimits(input.dataset?.wpm)}`;
}
function scriptLengthWatch(input){if(typeof input?.addEventListener!=='function')return;input.addEventListener('input',()=>scriptLengthHint(input));scriptLengthHint(input);}
