const byId = id => document.getElementById(id);
const headers = {'Content-Type': 'application/json', 'X-Northstar': 'operator'};
let mode;
let imageUrl;
let activeRun;

async function request(path, body) {
  const options = {headers, cache: 'no-store'};
  if (body !== undefined) Object.assign(options, {method: 'POST', body: JSON.stringify(body)});
  const response = await fetch(path, options);
  if (response.ok) return response;
  const result = await response.json();
  throw new Error(typeof result.detail === 'string' ? result.detail : JSON.stringify(result.detail));
}

async function json(path, body) { return (await request(path, body)).json(); }

function link(parent, text, url) {
  const node = document.createElement('a');
  node.textContent = text;
  node.href = url;
  node.target = '_blank';
  node.rel = 'noopener';
  parent.append(node);
}

function options(select, values, previous) {
  select.replaceChildren(...values.map(([id, label]) => new Option(label, id)));
  if (values.some(([id]) => id === previous)) select.value = previous;
}

async function observe() {
  try {
    const data = await json('/api/observe');
    const connected = mode === 'sim' ? data.simulator?.available : mode === 'apple' ? data.feedback?.available : data.health?.data?.station_connected;
    const recorder = mode === 'jetson' && data.recorder?.data?.station_reachable ? ' · recorder connected' : '';
    const age = data.feedback?.data?.file_age_seconds;
    const label = {sim:'ElRobot rehearsal model', apple:'Apple Picking Jetson feedback', jetson:'ElRobot Station'}[mode];
    byId('status').textContent = `${label} · ${connected ? 'connected' : mode === 'apple' ? 'manual notes available' : 'awaiting connection'}${typeof age === 'number' ? ' · last update ' + age + 's ago' : ''}${recorder}`;
    byId('feedback').textContent = JSON.stringify(data, null, 2);
    const cameras = byId('camera');
    const available = data.cameras?.data ?? [];
    cameras.hidden = !available.length;
    options(cameras, available.map(camera => [camera.id, camera.name || camera.id]), cameras.value);
  } catch (error) {
    byId('status').textContent = error.message;
  } finally {
    setTimeout(observe, 1800);
  }
}

async function snapshot() {
  const id = byId('camera').value;
  const response = await request('/api/frame' + (id ? `?camera_id=${encodeURIComponent(id)}` : ''));
  if (imageUrl) URL.revokeObjectURL(imageUrl);
  imageUrl = URL.createObjectURL(await response.blob());
  byId('image').src = imageUrl;
  byId('image').hidden = false;
  byId('frame-message').textContent = `Received ${new Date().toLocaleTimeString()}.`;
}

async function loadRuns(selected) {
  const runs = await json('/api/runs');
  const history = byId('history');
  byId('history-label').hidden = !runs.length;
  options(history, runs.map(run => [run.id, `${run.label} · ${run.outcome || 'open'}`]), selected);
  await loadRun(history.value);
}

async function loadRun(id) {
  const timeline = byId('timeline');
  const exports = byId('exports');
  timeline.replaceChildren();
  exports.replaceChildren();
  activeRun = undefined;
  byId('event').hidden = true;
  if (!id) return;
  const events = await json(`/api/runs/${id}`);
  if (byId('history').value !== id) return;
  if (events.at(-1)?.kind !== 'end') {
    activeRun = id;
    byId('event').hidden = false;
  }
  link(exports, 'Download trace', `/api/runs/${id}/export`);
  if (events[0].recording_id) {
    link(exports, 'Replay Station recording', `http://127.0.0.1:18900/recordings/${encodeURIComponent(events[0].recording_id)}/viewer`);
  }
  for (const event of events) {
    const entry = document.createElement('li');
    const label = document.createElement('strong');
    label.textContent = `${new Date(event.timestamp).toLocaleTimeString()} · ${event.label}` + (event.outcome ? ` · ${event.outcome}` : '');
    entry.append(label);
    if (event.note) {
      const note = document.createElement('p');
      note.textContent = event.note;
      entry.append(note);
    }
    if (event.image) link(entry, 'Saved frame', `/api/runs/${id}/images/${event.image}`);
    if (event.result) {
      const {apple_deposited, distractor_disturbed, cycle_seconds, failed_phase} = event.result;
      const verdict = value => value == null ? 'unknown' : value ? 'yes' : 'no';
      const measurement = document.createElement('p');
      measurement.textContent = `Apple deposited: ${verdict(apple_deposited)} · Distractor disturbed: ${verdict(distractor_disturbed)}` +
        (cycle_seconds == null ? '' : ` · ${cycle_seconds}s`) + (failed_phase ? ` · Failed at ${failed_phase}` : '');
      entry.append(measurement);
    }
    if (event.recorder_error || event.capture_error) {
      const issue = document.createElement('p');
      issue.textContent = JSON.stringify(event.recorder_error || event.capture_error);
      entry.append(issue);
    }
    const details = document.createElement('details');
    const summary = document.createElement('summary');
    summary.textContent = 'Recorded state';
    const state = document.createElement('pre');
    state.textContent = JSON.stringify(event.state, null, 2);
    details.append(summary, state);
    entry.append(details);
    timeline.append(entry);
  }
}

async function saveEvent(event) {
  const message = byId('event-message');
  const controls = [...document.querySelectorAll('form button')];
  controls.forEach(button => { button.disabled = true; });
  try {
    const saved = await json('/api/runs', event);
    await loadRuns(saved.run_id);
    message.textContent = saved.recorder_error || saved.capture_error ? 'Saved with an evidence warning. See the timeline.' : 'Saved.';
    if (event.kind !== 'begin') byId('event').reset();
  } catch (error) { message.textContent = error.message; }
  finally { controls.forEach(button => { button.disabled = false; }); }
}

function mark(kind) {
  if (!activeRun) return;
  const values = new FormData(byId('event'));
  const boolean = name => values.get(name) === '' ? null : values.get(name) === 'yes';
  const result = kind === 'end' ? {apple_deposited: boolean('apple'), distractor_disturbed: boolean('distractor'),
    cycle_seconds: values.get('seconds') === '' ? null : Number(values.get('seconds')), failed_phase: values.get('failed_phase') || null} : null;
  return saveEvent({kind, run_id: activeRun, label: values.get('label').trim() || (kind === 'end' ? 'Outcome' : 'Observation'),
    note: values.get('note'), capture: values.has('capture'), camera_id: byId('camera').value || null,
    outcome: kind === 'end' ? values.get('outcome') : null, result});
}

byId('snapshot').onclick = async () => {
  const button = byId('snapshot');
  button.disabled = true;
  try { await snapshot(); } catch (error) { byId('frame-message').textContent = error.message; }
  finally { button.disabled = false; }
};
byId('history').onchange = () => loadRun(byId('history').value).catch(error => { byId('event-message').textContent = error.message; });
byId('attempt').onsubmit = event => {
  event.preventDefault();
  const values = new FormData(event.currentTarget);
  return saveEvent({kind: 'begin', label: values.get('label').trim(), record: mode === 'jetson' && values.has('record')});
};
byId('event').onsubmit = event => { event.preventDefault(); return mark('mark'); };
byId('finish').onclick = () => { if (byId('event').reportValidity()) return mark('end'); };

async function start() {
  const config = await json('/api/config');
  mode = config.mode;
  byId('record-option').hidden = mode !== 'jetson';
  for (const [label, url] of Object.entries(config.links)) link(byId('links'), label, url);
  observe();
  await loadRuns();
}
start().catch(error => { byId('status').textContent = error.message; });
