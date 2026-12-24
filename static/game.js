const $ = selector => document.querySelector(selector);
const state = JSON.parse($('#state').textContent);
const {clues, letters} = state;
const grid = $('#grid');
const form = $('#game');
const cells = new Map();
let active = 0;
let cursor;
let busy = false;

function button(text, handler, parent) {
    const el = document.createElement('button');
    el.type = 'button';
    el.textContent = text;
    el.onclick = handler;
    parent.append(el);
    return el;
}

function select(index, key) {
    if (busy) return;
    active = index;
    const keys = clues[index].keys;
    cursor = key || keys.find(k => !letters[k]) || keys[0];
    $('#note').textContent = '';
    draw();
}

function chooseCell(key) {
    const matches = cells.get(key).words;
    let index = matches.includes(active) ? active : matches[0];
    if (matches.length > 1 && (cursor === key || state.hits.includes(index))) {
        index = matches.find(i => i !== index);
    }
    select(index, key);
}

let number = 0;
clues.forEach((clue, i) => {
    clue.keys.forEach((key, pos) => {
        if (!cells.has(key)) {
            const el = button('', () => chooseCell(key), grid);
            cells.set(key, {el, words:[]});
        }
        const cell = cells.get(key);
        cell.words.push(i);
        if (!pos) cell.el.dataset.number = cell.el.dataset.number || String(++number);
    });
    clue.number = cells.get(clue.keys[0]).el.dataset.number;
    clue.arrow = clue.down ? '↓' : '→';
    clue.el = button('', () => select(i), $('#list'));
    const num = document.createElement('span');
    num.textContent = clue.number + '.';
    const title = document.createElement('b');
    title.textContent = clue.text;
    const arrow = document.createElement('span');
    arrow.textContent = clue.arrow;
    clue.preview = document.createElement('span');
    clue.preview.className = 'preview';
    clue.preview.lang = 'os';
    clue.el.append(num,title,arrow,clue.preview);
});
const ids = [...cells.keys()].map(Number);
const xs = ids.map(n => n%10);
const ys = ids.map(n => Math.floor(n/10));
const size = 1 + Math.max(Math.max(...xs)-Math.min(...xs),Math.max(...ys)-Math.min(...ys));
grid.style.setProperty('--n', size);
const dx = size - (Math.max(...xs) - Math.min(...xs) + 1);
const dy = size - (Math.max(...ys) - Math.min(...ys) + 1);
grid.style.transform = `translate(${50*dx/size}%, ${50*dy/size}%)`;
for (const [key, {el}] of cells) {
    el.style.gridColumn = Number(key)%10 - Math.min(...xs) + 1;
    el.style.gridRow = Math.floor(Number(key)/10) - Math.min(...ys) + 1;
}

function draw() {
    const clue = clues[active];
    const solved = state.hits.includes(active);
    $('#progress').textContent = state.hits.length + ' из ' + clues.length + ' слов';
    $('#meter').value = state.hits.length;
    $('#hint').disabled = solved;
    for (const [key, cell] of cells) {
        cell.el.textContent = letters[key] || '';
        cell.el.classList.toggle('filled', Boolean(letters[key]));
        cell.el.classList.toggle('marked', clue.keys.includes(key));
        cell.el.classList.toggle('cursor', key === cursor && !solved);
        cell.el.setAttribute('aria-label',cell.words.map(i => clues[i].text).join(', ') + ' · ' + (letters[key] || 'пусто'));
    }
    clues.forEach((c,i) => {
        c.el.classList.toggle('chosen',i === active);
        c.el.setAttribute('aria-pressed',String(i===active));
        c.preview.textContent = c.keys.map(k => letters[k] || '_').join('');
        c.el.setAttribute('aria-label', c.number + ' ' + c.text + (c.down ? ' по вертикали' : ' по горизонтали'));
        c.el.classList.toggle('solved',state.hits.includes(i));
    });
    const list = $('#list');
    if (list.scrollHeight > list.clientHeight + 1) {
        list.scrollTop += clue.el.getBoundingClientRect().top - list.getBoundingClientRect().top;
    }
    if (list.scrollWidth > list.clientWidth + 1) {
        list.scrollLeft += clue.el.getBoundingClientRect().left - list.getBoundingClientRect().left;
    }
}

let pending = Promise.resolve();
function enter(letter) {
    pending = pending.then(() => submitLetter(letter));
}
async function submitLetter(letter) {
    if (busy || !$('#keyboard') || $('dialog[open]')) return;
    const keys = clues[active].keys;
    if (letters[cursor]) {
        const offset = keys.indexOf(cursor) + 1;
        cursor = [...keys.slice(offset), ...keys.slice(0,offset)].find(k => !letters[k]);
    }
    if (!cursor) {
        const next = clues.findIndex((_,i) => !state.hits.includes(i));
        if (next >= 0) select(next);
        return;
    }
    busy = true;
    const body = new FormData(form);
    body.set('cell',cursor);
    body.set('action',letter ? 'letter' : 'hint');
    if (letter) body.set('letter',letter);
    try {
        const response = await fetch(form.action,{method:'POST',body,signal:AbortSignal.timeout(18000)});
        if (response.redirected || response.status===409 || response.status===400) {
            location.reload();
            return;
        }
        if (!response.ok) throw Error();
        const data = await response.json();
        document.querySelectorAll('[name=revision]').forEach(input => input.value=data.revision);
        if (!data.correct) {
            $('#note').textContent = 'Попробуй ещё';
            cells.get(cursor).el.animate([{transform:'translateX(-3px)'},{transform:'translateX(3px)'},{transform:'none'}],{duration:140,iterations:2});
            return;
        }
        letters[cursor] = data.letter;
        state.hits = data.hits;
        const solved = state.hits.includes(active);
        if (solved) active = clues.findIndex((_,i) => !state.hits.includes(i));
        const order = clues[active].keys;
        const offset = solved ? 0 : order.indexOf(cursor) + 1;
        cursor = [...order.slice(offset),...order.slice(0,offset)].find(k => !letters[k]);
        $('#note').textContent = solved ? 'Слово найдено!' : '';
        draw();
    } catch {
        $('#note').textContent = 'Повтори ввод';
    } finally {
        busy = false;
    }
}

const rows = ['ЙЦУКЕНГШЩЗХЪ','ФЫВАПРОЛДЖЭ','ЯЧСМИТЬБЮӔ'];
if ($('#keyboard')) {
    for (const row of rows) {
        const line = document.createElement('div');
        $('#keyboard').append(line);
        for (const letter of row) button(letter,()=>enter(letter),line);
    }
}
$('#hint').onclick = () => { if (!busy) enter(null); };
document.addEventListener('keydown',e => {
    if ($('dialog[open]') || e.ctrlKey || e.altKey || e.metaKey || e.repeat) return;
    if (e.key.startsWith('Arrow') && cursor) {
        e.preventDefault();
        const offset = {ArrowUp:-10, ArrowDown:10, ArrowLeft:-1, ArrowRight:1}[e.key];
        const key = String(Number(cursor)+offset);
        if (cells.has(key) && (Math.abs(offset)===10 || Math.floor(key/10)===Math.floor(cursor/10))) chooseCell(key);
        return;
    }
    const c = e.key.toUpperCase().replace(/[ЁÆ]/g,'Ӕ');
    if (c.length === 1 && rows.join('').includes(c)) enter(c);
});
document.addEventListener('click',e => {
    const b = e.target.closest('button');
    if (b?.dataset.open && !busy) {
        $('dialog[open]')?.close();
        $('#'+b.dataset.open).showModal();
    }
    if (b?.hasAttribute('data-close')) b.closest('dialog').close();
});
select(Math.max(0,clues.findIndex((_,i)=>!state.hits.includes(i))));
$('#result')?.showModal();
