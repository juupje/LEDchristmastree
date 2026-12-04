const stepsElement = document.querySelector('#steps');
const stepCounter = document.querySelector('#step-counter');
const captureButton = document.querySelector('#capture-button');
const regressionButton = document.querySelector('#regression-button');
const statusElement = document.querySelector('#task-status');
const statusText = document.querySelector('#status-text');
const messageElement = document.querySelector('#task-message');
const cameraIndex = document.querySelector('#camera-index');
const previewToggle = document.querySelector('#preview-toggle');
const previewPanel = document.querySelector('#preview-panel');
const cameraFeed = document.querySelector('#camera-feed');
const resultsElement = document.querySelector('#results');
const coordinateRows = document.querySelector('#coordinate-rows');
const coordinateFilter = document.querySelector('#coordinate-filter');
const missingCount = document.querySelector('#missing-count');
const emptyState = document.querySelector('#empty-state');
const toast = document.querySelector('#toast');

let selectedAngle = 0;
let coordinates = [];
let missingIds = [];
let toastTimer;
let previousTaskStatus = null;
let initializedSteps = false;

async function api(url, options = {}) {
    const response = await fetch(url, {
        ...options,
        headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    });
    const data = await response.json();
    if (!response.ok || data.success === false) throw new Error(data.message || `Request failed (${response.status})`);
    return data;
}

function showToast(message) {
    toast.textContent = message;
    toast.classList.add('is-visible');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toast.classList.remove('is-visible'), 2800);
}

function drawSteps(status) {
    stepCounter.textContent = `STEP ${Math.floor(selectedAngle / 45) + 1} / 8`;
    stepsElement.replaceChildren();
    status.angles.forEach((angle) => {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'step';
        button.classList.toggle('is-done', status.completed.includes(angle));
        button.classList.toggle('is-selected', selectedAngle === angle);
        button.innerHTML = `<strong>${angle}°</strong><span>${status.completed.includes(angle) ? 'Captured' : 'Pending'}</span>`;
        button.setAttribute('aria-pressed', String(selectedAngle === angle));
        button.addEventListener('click', () => {
            selectedAngle = angle;
            drawSteps(status);
        });
        stepsElement.append(button);
    });
}

function updateStatus(status) {
    if (!initializedSteps) {
        selectedAngle = status.angles.find((angle) => !status.completed.includes(angle)) ?? status.angles[status.angles.length - 1];
        initializedSteps = true;
    }
    if (previousTaskStatus === 'running' && status.status === 'complete' && status.operation === 'capture') {
        const nextAngle = status.angles.find((angle) => !status.completed.includes(angle));
        if (nextAngle !== undefined) selectedAngle = nextAngle;
    }
    const justCompletedRegression = previousTaskStatus === 'running' && status.status === 'complete' && status.operation === 'regression';
    previousTaskStatus = status.status;
    drawSteps(status);
    const running = status.status === 'running';
    statusElement.classList.toggle('is-running', running);
    statusElement.classList.toggle('is-error', status.status === 'error');
    statusText.textContent = running ? `${status.operation === 'capture' ? `Capturing ${status.angle}°` : 'Solving coordinates'}` : status.status === 'error' ? 'Task failed' : status.message;
    messageElement.textContent = status.error || status.message || 'Select an angle, rotate the tree to match, then capture.';
    captureButton.disabled = running;
    regressionButton.disabled = running || !status.regression_ready;
    if (justCompletedRegression) loadCoordinates();
}

async function refreshStatus() {
    try { updateStatus(await api('/calibration/api/status')); }
    catch (error) { messageElement.textContent = error.message; }
}

async function loadCoordinates() {
    try {
        const result = await api('/calibration/api/coordinates');
        coordinates = result.coordinates;
        missingIds = result.missing;
        resultsElement.hidden = false;
        missingCount.textContent = `${missingIds.length} need attention`;
        drawCoordinateRows();
    } catch (error) {
        if (error.message !== 'Run regression to create coordinates') showToast(error.message);
    }
}

function drawCoordinateRows() {
    coordinateRows.replaceChildren();
    const ids = coordinates.map((_, id) => id).filter((id) => coordinateFilter.value === 'all' || missingIds.includes(id));
    emptyState.hidden = ids.length !== 0;
    for (const id of ids) {
        const row = document.createElement('tr');
        row.classList.toggle('is-missing', missingIds.includes(id));
        const ledCell = document.createElement('td');
        ledCell.className = 'led-id';
        ledCell.textContent = String(id).padStart(3, '0');
        row.append(ledCell);
        const fields = [];
        for (let axis = 0; axis < 3; axis += 1) {
            const cell = document.createElement('td');
            const input = document.createElement('input');
            input.className = 'coordinate-input';
            input.type = 'number';
            input.step = 'any';
            input.value = Number.isFinite(coordinates[id][axis]) ? coordinates[id][axis].toFixed(2) : '';
            input.setAttribute('aria-label', `LED ${id} ${'XYZ'[axis]} coordinate`);
            input.placeholder = 'unset';
            cell.append(input);
            row.append(cell);
            fields.push(input);
        }
        const identifyCell = document.createElement('td');
        const identify = document.createElement('button');
        identify.type = 'button';
        identify.className = 'identify-button';
        identify.textContent = 'Light LED';
        identify.setAttribute('aria-pressed', 'false');
        identify.addEventListener('click', async () => {
            const active = identify.getAttribute('aria-pressed') !== 'true';
            try {
                await api(`/calibration/api/led/${id}`, { method: 'POST', body: JSON.stringify({ state: active }) });
                identify.setAttribute('aria-pressed', String(active));
                identify.classList.toggle('is-on', active);
                identify.textContent = active ? 'Turn off' : 'Light LED';
            } catch (error) { showToast(error.message); }
        });
        identifyCell.append(identify);
        row.append(identifyCell);
        const saveCell = document.createElement('td');
        const save = document.createElement('button');
        save.type = 'button';
        save.className = 'save-button';
        save.textContent = 'Save';
        save.addEventListener('click', async () => {
            const values = fields.map((input) => Number(input.value));
            fields.forEach((input) => input.classList.toggle('invalid', input.value.trim() === '' || !Number.isFinite(Number(input.value))));
            if (fields.some((input) => input.value.trim() === '' || !Number.isFinite(Number(input.value)))) {
                showToast('Enter a finite X, Y, and Z value.');
                return;
            }
            try {
                await api(`/calibration/api/coordinates/${id}`, {
                    method: 'POST', body: JSON.stringify({ x: values[0], y: values[1], z: values[2] }),
                });
                coordinates[id] = values;
                missingIds = missingIds.filter((missingId) => missingId !== id);
                missingCount.textContent = `${missingIds.length} need attention`;
                if (coordinateFilter.value === 'missing') drawCoordinateRows();
                else row.classList.remove('is-missing');
                showToast(`LED ${id} coordinates saved.`);
            } catch (error) { showToast(error.message); }
        });
        saveCell.append(save);
        row.append(saveCell);
        coordinateRows.append(row);
    }
}

captureButton.addEventListener('click', async () => {
    previewToggle.checked = false;
    previewPanel.hidden = true;
    cameraFeed.removeAttribute('src');
    try {
        await api('/calibration/api/capture', {
            method: 'POST',
            body: JSON.stringify({ angle: selectedAngle, camera: Number(cameraIndex.value) }),
        });
        await refreshStatus();
    } catch (error) { showToast(error.message); }
});

regressionButton.addEventListener('click', async () => {
    try {
        await api('/calibration/api/regression', { method: 'POST', body: '{}' });
        await refreshStatus();
    } catch (error) { showToast(error.message); }
});

previewToggle.addEventListener('change', () => {
    previewPanel.hidden = !previewToggle.checked;
    if (previewToggle.checked) cameraFeed.src = `/calibration/camera?camera=${encodeURIComponent(cameraIndex.value)}&t=${Date.now()}`;
    else cameraFeed.removeAttribute('src');
});

cameraIndex.addEventListener('change', () => {
    if (previewToggle.checked) cameraFeed.src = `/calibration/camera?camera=${encodeURIComponent(cameraIndex.value)}&t=${Date.now()}`;
});

coordinateFilter.addEventListener('change', drawCoordinateRows);

refreshStatus().then(() => loadCoordinates());
setInterval(refreshStatus, 1500);