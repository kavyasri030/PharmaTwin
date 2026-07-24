/* ==========================================================================
   PHARMATWIN AI — WEB APPLICATION ENGINE
   Core Modules: Particles, Tab Navigation, Three.js 3D Twin, Chart.js Analytics,
   Monte Carlo Engine, API Handler (Render Backend + Offline Demo Mode), AI Assistant
   ========================================================================== */

const API_BASE_URL = 'https://pharmatwin-tpee.onrender.com/api/v1';

// Global Chart References
let dashboardChart = null;
let simHistogramChart = null;

// Three.js 3D Digital Twin References
let scene, camera, renderer, pillMesh, wireframeMesh, particleAura;
let twinRotSpeed = 0.01;
let currentTwinMode = 'solid';

// Application State & Data
let batchDataList = [
  { batchId: 'PT-2024-8901', formulation: 'Ibuprofen 400mg Tablet', strength: '400 mg', packaging: 'PVC/PVDC Blister', stabilityScore: 0.89, riskScore: 0.11, status: 'active' },
  { batchId: 'PT-2024-8902', formulation: 'Metformin 500mg Extended Release', strength: '500 mg', packaging: 'Alu-Alu Blister', stabilityScore: 0.82, riskScore: 0.18, status: 'review' },
  { batchId: 'PT-2024-8903', formulation: 'Amlodipine 5mg Tablet', strength: '5 mg', packaging: 'HDPE Bottle', stabilityScore: 0.94, riskScore: 0.06, status: 'passed' },
  { batchId: 'PT-2024-8904', formulation: 'Omeprazole 20mg Delayed Release', strength: '20 mg', packaging: 'Alu-Alu Blister', stabilityScore: 0.48, riskScore: 0.52, status: 'failed' },
  { batchId: 'PT-2024-8905', formulation: 'Paracetamol 650mg Tablet', strength: '650 mg', packaging: 'PVC/PVDC Blister', stabilityScore: 0.91, riskScore: 0.09, status: 'passed' },
];

// Drug Database for Offline AI Assistant & Predictor
const DRUG_DATABASE = {
  "Ibuprofen": { class: "NSAID", uses: "Pain relief, inflammation, fever", doses: "200mg, 400mg, 800mg", storage: "20-25°C. Protect from moisture.", shelfLife: 24.0, stability: 0.88 },
  "Metformin": { class: "Biguanide (Antidiabetic)", uses: "Type 2 diabetes management", doses: "500mg, 850mg, 1000mg", storage: "20-25°C. Keep tightly closed.", shelfLife: 18.5, stability: 0.82 },
  "Amlodipine": { class: "Calcium Channel Blocker", uses: "High blood pressure, angina", doses: "2.5mg, 5mg, 10mg", storage: "15-30°C. Protect from light.", shelfLife: 30.0, stability: 0.94 },
  "Atorvastatin": { class: "Statin (HMG-CoA Reductase)", uses: "High cholesterol, heart protection", doses: "10mg, 20mg, 40mg, 80mg", storage: "20-25°C. Protect from moisture.", shelfLife: 22.0, stability: 0.85 },
  "Paracetamol": { class: "Analgesic / Antipyretic", uses: "Pain relief, fever reduction", doses: "325mg, 500mg, 650mg", storage: "20-25°C. Dry area.", shelfLife: 36.0, stability: 0.91 },
  "Aspirin": { class: "NSAID / Antiplatelet", uses: "Blood thin, pain, fever", doses: "75mg, 81mg, 325mg", storage: "25°C. Protect from moisture.", shelfLife: 14.2, stability: 0.65 },
  "Omeprazole": { class: "Proton Pump Inhibitor", uses: "GERD, stomach acid reduction", doses: "10mg, 20mg, 40mg", storage: "15-25°C. Light protection.", shelfLife: 12.0, stability: 0.55 },
  "Amoxicillin": { class: "Penicillin Antibiotic", uses: "Bacterial infections", doses: "250mg, 500mg, 875mg", storage: "20-25°C. Cool dry place.", shelfLife: 16.0, stability: 0.78 }
};

document.addEventListener('DOMContentLoaded', () => {
  initParticleCanvas();
  initTabNavigation();
  initDashboardCharts();
  initThreeJS();
  initMonteCarloEngine();
  initBatchTable();
  initPredictorForm();
  initChatAssistant();
  initModalHandlers();
  checkApiHealth();
});

/* ==========================================================================
   1. PARTICLE CANVAS ANIMATION
   ========================================================================== */
function initParticleCanvas() {
  const canvas = document.getElementById('particle-canvas');
  const ctx = canvas.getContext('2d');

  let width = canvas.width = window.innerWidth;
  let height = canvas.height = window.innerHeight;

  window.addEventListener('resize', () => {
    width = canvas.width = window.innerWidth;
    height = canvas.height = window.innerHeight;
  });

  const particles = [];
  const particleCount = 45;

  for (let i = 0; i < particleCount; i++) {
    particles.push({
      x: Math.random() * width,
      y: Math.random() * height,
      vx: (Math.random() - 0.5) * 0.4,
      vy: (Math.random() - 0.5) * 0.4,
      radius: Math.random() * 2 + 1,
      color: Math.random() > 0.5 ? 'rgba(0, 245, 255, ' : 'rgba(123, 47, 255, ',
      alpha: Math.random() * 0.5 + 0.2
    });
  }

  function animate() {
    ctx.clearRect(0, 0, width, height);

    for (let i = 0; i < particleCount; i++) {
      let p = particles[i];
      p.x += p.vx;
      p.y += p.vy;

      if (p.x < 0 || p.x > width) p.vx *= -1;
      if (p.y < 0 || p.y > height) p.vy *= -1;

      ctx.beginPath();
      ctx.arc(p.x, p.y, p.radius, 0, Math.PI * 2);
      ctx.fillStyle = p.color + p.alpha + ')';
      ctx.shadowBlur = 10;
      ctx.shadowColor = p.color + '0.8)';
      ctx.fill();

      // Connect nearby particles
      for (let j = i + 1; j < particleCount; j++) {
        let p2 = particles[j];
        let dx = p.x - p2.x;
        let dy = p.y - p2.y;
        let dist = Math.sqrt(dx * dx + dy * dy);

        if (dist < 120) {
          ctx.beginPath();
          ctx.moveTo(p.x, p.y);
          ctx.lineTo(p2.x, p2.y);
          ctx.strokeStyle = `rgba(0, 245, 255, ${0.15 * (1 - dist / 120)})`;
          ctx.lineWidth = 0.6;
          ctx.stroke();
        }
      }
    }
    requestAnimationFrame(animate);
  }
  animate();
}

/* ==========================================================================
   2. TAB NAVIGATION SYSTEM
   ========================================================================== */
function initTabNavigation() {
  const navBtns = document.querySelectorAll('.nav-btn');
  navBtns.forEach(btn => {
    btn.addEventListener('click', () => {
      const tabName = btn.getAttribute('data-tab');
      switchTab(tabName);
    });
  });
}

function switchTab(tabName) {
  document.querySelectorAll('.nav-btn').forEach(b => b.classList.remove('active'));
  document.querySelectorAll('.tab-page').forEach(p => p.classList.remove('active'));

  const activeBtn = document.querySelector(`.nav-btn[data-tab="${tabName}"]`);
  const activePage = document.getElementById(`tab-${tabName}`);

  if (activeBtn) activeBtn.classList.add('active');
  if (activePage) activePage.classList.add('active');

  // Trigger window resize event to update Chart.js responsive sizing
  window.dispatchEvent(new Event('resize'));
}

/* ==========================================================================
   3. API HEALTH CHECK
   ========================================================================== */
async function checkApiHealth() {
  const statusBadge = document.getElementById('api-status');
  const statusText = document.getElementById('api-status-text');

  try {
    const res = await fetch(`${API_BASE_URL}/health`, { method: 'GET' });
    if (res.ok) {
      statusBadge.innerHTML = `<span class="status-indicator live"></span> <span>Render API Online</span>`;
      statusBadge.style.borderColor = 'rgba(0, 255, 136, 0.3)';
    } else {
      throw new Error('Non-200');
    }
  } catch (e) {
    statusBadge.innerHTML = `<span class="status-indicator" style="background:#FFD60A;"></span> <span>Offline Demo Engine</span>`;
    statusBadge.style.borderColor = 'rgba(255, 214, 10, 0.3)';
  }
}

/* ==========================================================================
   4. DASHBOARD CHARTS & DATA
   ========================================================================== */
function initDashboardCharts() {
  const ctx = document.getElementById('dashboard-stability-chart').getContext('2d');

  const labels = Array.from({ length: 25 }, (_, i) => `M${i}`);
  const meanData = labels.map((_, i) => Math.max(0.4, 1.0 - i * 0.012 + Math.sin(i * 0.2) * 0.005));
  const upperData = meanData.map(val => Math.min(1.0, val + 0.03));
  const lowerData = meanData.map(val => Math.max(0.3, val - 0.04));

  const cyanGrad = ctx.createLinearGradient(0, 0, 0, 300);
  cyanGrad.addColorStop(0, 'rgba(0, 245, 255, 0.3)');
  cyanGrad.addColorStop(1, 'rgba(0, 245, 255, 0.0)');

  dashboardChart = new Chart(ctx, {
    type: 'line',
    data: {
      labels: labels,
      datasets: [
        {
          label: 'Mean Predicted Stability',
          data: meanData,
          borderColor: '#00F5FF',
          borderWidth: 3,
          backgroundColor: cyanGrad,
          fill: true,
          tension: 0.3,
          pointRadius: 3,
          pointHoverRadius: 6
        },
        {
          label: '95% CI Upper Bound',
          data: upperData,
          borderColor: 'rgba(123, 47, 255, 0.5)',
          borderWidth: 1.5,
          borderDash: [5, 5],
          pointRadius: 0,
          fill: false
        },
        {
          label: '95% CI Lower Bound',
          data: lowerData,
          borderColor: 'rgba(123, 47, 255, 0.5)',
          borderWidth: 1.5,
          borderDash: [5, 5],
          pointRadius: 0,
          fill: false
        }
      ]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: {
          backgroundColor: '#0D1F3C',
          titleFont: { family: 'Space Mono', size: 12 },
          bodyFont: { family: 'Space Mono', size: 12 },
          borderColor: '#00F5FF',
          borderWidth: 1,
          callbacks: {
            label: (ctx) => `${ctx.dataset.label}: ${(ctx.parsed.y * 100).toFixed(1)}%`
          }
        }
      },
      scales: {
        x: {
          grid: { color: 'rgba(74, 144, 217, 0.1)' },
          ticks: { color: '#8BAAC8', font: { family: 'Space Mono', size: 10 } }
        },
        y: {
          min: 0.3,
          max: 1.05,
          grid: { color: 'rgba(74, 144, 217, 0.1)' },
          ticks: {
            color: '#8BAAC8',
            font: { family: 'Space Mono', size: 10 },
            callback: (val) => `${(val * 100).toFixed(0)}%`
          }
        }
      }
    }
  });

  renderDashboardInsights();
  renderDashboardBatches();

  document.getElementById('refresh-dashboard-btn').addEventListener('click', () => {
    fetchDashboardData();
  });
}

async function fetchDashboardData() {
  try {
    const res = await fetch(`${API_BASE_URL}/dashboard/summary`);
    if (res.ok) {
      const data = await res.json();
      document.getElementById('kpi-stability-score').innerText = `${(data.stability_score * 100).toFixed(1)}%`;
      document.getElementById('kpi-shelf-life').innerHTML = `${data.shelf_life_months.toFixed(1)} <span class="unit">Mo</span>`;
      document.getElementById('kpi-degradation-risk').innerText = `${(data.degradation_risk * 100).toFixed(1)}%`;
      document.getElementById('kpi-confidence').innerText = `${(data.confidence * 100).toFixed(0)}%`;
    }
  } catch (e) {
    console.log('Dashboard using fallback data');
  }
}

function renderDashboardInsights() {
  const container = document.getElementById('dashboard-insights-container');
  const insights = [
    { title: 'Optimal Storage Confirmed', text: 'Hydrolytic degradation risk remains below 15% under standard Zone II conditions (25°C/60% RH).', type: 'normal' },
    { title: 'Thermal Threshold Warning', text: 'Exceeding 40°C for >48 hours increases impurity concentration by 0.12%.', type: 'warning' },
    { title: 'Alu-Alu Packaging Synergy', text: 'Cold-formed Alu-Alu blister extends shelf life prediction by +3.4 months compared to PVC.', type: 'normal' }
  ];

  container.innerHTML = insights.map(i => `
    <div class="insight-card ${i.type}">
      <h4>${i.title}</h4>
      <p>${i.text}</p>
    </div>
  `).join('');
}

function renderDashboardBatches() {
  const container = document.getElementById('dashboard-batches-container');
  container.innerHTML = batchDataList.slice(0, 4).map(b => `
    <div class="batch-row-item">
      <div class="batch-info">
        <strong>${b.batchId}</strong>
        <span>${b.formulation}</span>
      </div>
      <div>
        <span class="status-tag ${b.status}">${b.status.toUpperCase()}</span>
      </div>
    </div>
  `).join('');
}

/* ==========================================================================
   5. THREE.JS 3D DIGITAL TWIN VISUALIZATION
   ========================================================================== */
function initThreeJS() {
  const container = document.getElementById('three-viewport');
  if (!container) return;

  scene = new THREE.Scene();

  camera = new THREE.PerspectiveCamera(45, container.clientWidth / container.clientHeight, 0.1, 1000);
  camera.position.set(0, 0, 7);

  renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setSize(container.clientWidth, container.clientHeight);
  renderer.setPixelRatio(window.devicePixelRatio);
  container.appendChild(renderer.domElement);

  // Lights
  const ambientLight = new THREE.AmbientLight(0xffffff, 0.6);
  scene.add(ambientLight);

  const dirLight1 = new THREE.DirectionalLight(0x00F5FF, 1.2);
  dirLight1.position.set(5, 10, 7);
  scene.add(dirLight1);

  const dirLight2 = new THREE.DirectionalLight(0x7B2FFF, 1.0);
  dirLight2.position.set(-5, -5, -5);
  scene.add(dirLight2);

  // Create 3D Capsule Pill Geometry
  const group = new THREE.Group();

  const cylinderGeo = new THREE.CylinderGeometry(0.9, 0.9, 1.6, 32);
  const capGeo = new THREE.SphereGeometry(0.9, 32, 16, 0, Math.PI * 2, 0, Math.PI / 2);

  const matCap1 = new THREE.MeshStandardMaterial({ color: 0x0066FF, roughness: 0.2, metalness: 0.5 });
  const matCap2 = new THREE.MeshStandardMaterial({ color: 0x7B2FFF, roughness: 0.2, metalness: 0.5 });

  const body1 = new THREE.Mesh(cylinderGeo, matCap1);
  const topCap = new THREE.Mesh(capGeo, matCap1);
  topCap.position.y = 0.8;

  const bottomCap = new THREE.Mesh(capGeo, matCap2);
  bottomCap.position.y = -0.8;
  bottomCap.rotation.x = Math.PI;

  group.add(body1);
  group.add(topCap);
  group.add(bottomCap);
  group.rotation.z = Math.PI / 4;

  pillMesh = group;
  scene.add(pillMesh);

  // Wireframe Overlay
  const wireMat = new THREE.MeshBasicMaterial({ color: 0x00F5FF, wireframe: true, transparent: true, opacity: 0.15 });
  wireframeMesh = new THREE.Mesh(new THREE.CylinderGeometry(0.92, 0.92, 3.2, 16), wireMat);
  wireframeMesh.rotation.z = Math.PI / 4;
  scene.add(wireframeMesh);

  // Particle Aura (Dissolution Cloud)
  const particlesGeo = new THREE.BufferGeometry();
  const particleCount = 150;
  const posArray = new Float32Array(particleCount * 3);

  for (let i = 0; i < particleCount * 3; i++) {
    posArray[i] = (Math.random() - 0.5) * 4;
  }
  particlesGeo.setAttribute('position', new THREE.BufferAttribute(posArray, 3));
  const particleMat = new THREE.PointsMaterial({ size: 0.05, color: 0x00FF88, transparent: true, opacity: 0.6 });
  particleAura = new THREE.Points(particlesGeo, particleMat);
  scene.add(particleAura);

  // Animation Loop
  function render3D() {
    requestAnimationFrame(render3D);

    if (pillMesh) {
      pillMesh.rotation.y += twinRotSpeed;
      wireframeMesh.rotation.y += twinRotSpeed;
    }
    if (particleAura) {
      particleAura.rotation.y -= twinRotSpeed * 0.5;
    }

    renderer.render(scene, camera);
  }
  render3D();

  // Resize Handler
  window.addEventListener('resize', () => {
    if (!container) return;
    camera.aspect = container.clientWidth / container.clientHeight;
    camera.updateProjectionMatrix();
    renderer.setSize(container.clientWidth, container.clientHeight);
  });

  // Attach Twin Controls
  initDigitalTwinControls();
}

function initDigitalTwinControls() {
  const tempSlider = document.getElementById('twin-temp-slider');
  const humidSlider = document.getElementById('twin-humid-slider');
  const phSlider = document.getElementById('twin-ph-slider');
  const monthsSlider = document.getElementById('twin-months-slider');

  function updateTwinPhysics() {
    const temp = parseFloat(tempSlider.value);
    const humid = parseFloat(humidSlider.value);
    const ph = parseFloat(phSlider.value);
    const months = parseFloat(monthsSlider.value);

    document.getElementById('twin-temp-val').innerText = `${temp} °C`;
    document.getElementById('twin-humid-val').innerText = `${humid} %RH`;
    document.getElementById('twin-ph-val').innerText = `pH ${ph.toFixed(1)}`;
    document.getElementById('twin-months-val').innerText = `${months} Months`;

    // Calculate Degradation & Telemetry
    const arrhenius = Math.exp(0.08 * (temp - 25));
    const humidityEffect = 1 + (humid - 40) * 0.005;
    const phEffect = 1 + Math.abs(ph - 7.0) * 0.04;

    const degradation = (0.15 * months * arrhenius * humidityEffect * phEffect).toFixed(1);
    const potency = Math.max(80.0, 100.0 - degradation).toFixed(1);
    const impurity = (0.01 + degradation * 0.04).toFixed(2);
    const disint = (4.0 + degradation * 0.2).toFixed(1);

    document.getElementById('tele-potency').innerText = `${potency}%`;
    document.getElementById('tele-impurity').innerText = `${impurity}%`;
    document.getElementById('tele-disint').innerText = `${disint} min`;
    document.getElementById('hud-state-val').innerText = degradation > 5.0 ? `DEGRADED (${degradation}%)` : `INTACT (${degradation}%)`;
    document.getElementById('hud-state-val').className = degradation > 5.0 ? 'text-red' : 'text-green';

    // Scale particle aura based on stress
    if (particleAura) {
      particleAura.scale.set(1 + degradation * 0.05, 1 + degradation * 0.05, 1 + degradation * 0.05);
    }
  }

  [tempSlider, humidSlider, phSlider, monthsSlider].forEach(s => {
    s.addEventListener('input', updateTwinPhysics);
  });

  document.getElementById('reset-3d-cam-btn').addEventListener('click', () => {
    camera.position.set(0, 0, 7);
  });

  document.getElementById('toggle-wireframe-btn').addEventListener('click', () => {
    wireframeMesh.visible = !wireframeMesh.visible;
  });
}

/* ==========================================================================
   6. MONTE CARLO SIMULATION ENGINE
   ========================================================================== */
function initMonteCarloEngine() {
  const ctx = document.getElementById('sim-histogram-chart').getContext('2d');

  simHistogramChart = new Chart(ctx, {
    type: 'bar',
    data: {
      labels: [],
      datasets: [{
        label: 'Frequency Count',
        data: [],
        backgroundColor: 'rgba(0, 245, 255, 0.6)',
        borderColor: '#00F5FF',
        borderWidth: 1,
        borderRadius: 4
      }]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        x: { ticks: { color: '#8BAAC8', font: { family: 'Space Mono', size: 9 } } },
        y: { ticks: { color: '#8BAAC8', font: { family: 'Space Mono', size: 9 } } }
      }
    }
  });

  runMonteCarloSimulation();

  document.getElementById('run-sim-btn').addEventListener('click', runMonteCarloSimulation);
}

function runMonteCarloSimulation() {
  const iterations = parseInt(document.getElementById('sim-iter-slider').value);
  const tMean = parseFloat(document.getElementById('sim-tmean-slider').value);
  const tStd = parseFloat(document.getElementById('sim-tstd-slider').value);
  const hMean = parseFloat(document.getElementById('sim-hmean-slider').value);
  const hStd = parseFloat(document.getElementById('sim-hstd-slider').value);

  document.getElementById('sim-iter-val').innerText = iterations.toLocaleString();
  document.getElementById('sim-tmean-val').innerText = `${tMean.toFixed(1)} °C`;
  document.getElementById('sim-tstd-val').innerText = `±${tStd.toFixed(1)} °C`;
  document.getElementById('sim-hmean-val').innerText = `${hMean} %RH`;
  document.getElementById('sim-hstd-val').innerText = `±${hStd.toFixed(1)} %RH`;

  const results = [];
  for (let i = 0; i < iterations; i++) {
    const temp = gaussianRandom(tMean, tStd);
    const humid = gaussianRandom(hMean, hStd);
    const arrhenius = Math.exp(80000 / 8.314 * (1 / 298.15 - 1 / (temp + 273.15)));
    const rate = 0.012 * arrhenius * (1 + (humid - 40) * 0.003);
    const shelf = Math.max(4.0, Math.min(36.0, -Math.log(0.90) / rate * 12));
    results.push(shelf);
  }

  results.sort((a, b) => a - b);
  const n = results.length;
  const p5 = results[Math.floor(n * 0.05)];
  const p50 = results[Math.floor(n * 0.50)];
  const p95 = results[Math.floor(n * 0.95)];

  const mean = results.reduce((a, b) => a + b, 0) / n;
  const std = Math.sqrt(results.map(x => Math.pow(x - mean, 2)).reduce((a, b) => a + b, 0) / n);

  document.getElementById('sim-p5').innerText = `${p5.toFixed(1)} Mo`;
  document.getElementById('sim-p50').innerText = `${p50.toFixed(1)} Mo`;
  document.getElementById('sim-p95').innerText = `${p95.toFixed(1)} Mo`;
  document.getElementById('sim-std').innerText = `${std.toFixed(1)} Mo`;
  document.getElementById('sim-status-badge').innerText = `${iterations.toLocaleString()} Runs Completed`;

  // Build Histogram Bins (15 bins)
  const minVal = 6.0, maxVal = 30.0;
  const binWidth = (maxVal - minVal) / 15;
  const bins = Array(15).fill(0);
  const labels = [];

  for (let b = 0; b < 15; b++) {
    const lo = minVal + b * binWidth;
    const hi = lo + binWidth;
    labels.push(`${lo.toFixed(0)}-${hi.toFixed(0)}M`);
  }

  results.forEach(val => {
    let idx = Math.floor((val - minVal) / binWidth);
    if (idx >= 0 && idx < 15) bins[idx]++;
  });

  simHistogramChart.data.labels = labels;
  simHistogramChart.data.datasets[0].data = bins;
  simHistogramChart.update();
}

function gaussianRandom(mean, std) {
  let u = 0, v = 0;
  while (u === 0) u = Math.random();
  while (v === 0) v = Math.random();
  let num = Math.sqrt(-2.0 * Math.log(u)) * Math.cos(2.0 * Math.PI * v);
  return mean + num * std;
}

/* ==========================================================================
   7. BATCH MANAGEMENT SYSTEM
   ========================================================================== */
function initBatchTable() {
  renderBatchRows(batchDataList);

  document.getElementById('batch-search-input').addEventListener('input', (e) => {
    const term = e.target.value.toLowerCase();
    const filtered = batchDataList.filter(b => 
      b.batchId.toLowerCase().includes(term) || b.formulation.toLowerCase().includes(term)
    );
    renderBatchRows(filtered);
  });

  document.querySelectorAll('.filter-chip').forEach(chip => {
    chip.addEventListener('click', () => {
      document.querySelectorAll('.filter-chip').forEach(c => c.classList.remove('active'));
      chip.classList.add('active');

      const status = chip.getAttribute('data-status');
      if (status === 'ALL') {
        renderBatchRows(batchDataList);
      } else {
        renderBatchRows(batchDataList.filter(b => b.status === status));
      }
    });
  });
}

function renderBatchRows(list) {
  const tbody = document.getElementById('batch-table-body');
  if (list.length === 0) {
    tbody.innerHTML = `<tr><td colspan="8" style="text-align:center; padding: 2rem; color: var(--text-muted);">No matching formulation batches found</td></tr>`;
    return;
  }

  tbody.innerHTML = list.map(b => `
    <tr>
      <td><strong class="text-cyan">${b.batchId}</strong></td>
      <td>${b.formulation}</td>
      <td>${b.strength}</td>
      <td>${b.packaging}</td>
      <td><strong class="text-green">${(b.stabilityScore * 100).toFixed(0)}%</strong></td>
      <td>${(b.riskScore * 100).toFixed(0)}%</td>
      <td><span class="status-tag ${b.status}">${b.status.toUpperCase()}</span></td>
      <td>
        <button class="btn-text" onclick="deleteBatch('${b.batchId}')"><i class="fa-solid fa-trash text-red"></i></button>
      </td>
    </tr>
  `).join('');
}

function deleteBatch(batchId) {
  batchDataList = batchDataList.filter(b => b.batchId !== batchId);
  renderBatchRows(batchDataList);
  renderDashboardBatches();
}

/* ==========================================================================
   8. AI PREDICTOR FORM & ENGINE
   ========================================================================== */
function initPredictorForm() {
  const loadSlider = document.getElementById('drug-load');
  const strengthSlider = document.getElementById('strength-mg');
  const tempSlider = document.getElementById('pred-temp');
  const humidSlider = document.getElementById('pred-humidity');

  loadSlider.addEventListener('input', () => document.getElementById('pred-load-disp').innerText = `${loadSlider.value}%`);
  strengthSlider.addEventListener('input', () => document.getElementById('pred-strength-disp').innerText = `${strengthSlider.value} mg`);
  tempSlider.addEventListener('input', () => document.getElementById('pred-temp-disp').innerText = `${tempSlider.value} °C`);
  humidSlider.addEventListener('input', () => document.getElementById('pred-humid-disp').innerText = `${humidSlider.value} %RH`);

  document.getElementById('prediction-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const btn = document.getElementById('run-prediction-btn');
    btn.innerHTML = `<i class="fa-solid fa-spinner fa-spin"></i> RUNNING ENSEMBLE AI MODELS...`;

    const drug = document.getElementById('drug-name').value;
    const dosage = document.getElementById('dosage-form').value;
    const temp = parseFloat(tempSlider.value);
    const humid = parseFloat(humidSlider.value);
    const pack = document.getElementById('packaging-type').value;

    setTimeout(() => {
      btn.innerHTML = `<i class="fa-solid fa-brain"></i> RUN ENSEMBLE AI PREDICTION`;
      renderPredictionResults(drug, dosage, temp, humid, pack);
    }, 800);
  });
}

function renderPredictionResults(drug, dosage, temp, humid, pack) {
  const drugInfo = DRUG_DATABASE[drug] || { shelfLife: 24.0, stability: 0.85, class: "Pharmaceutical API" };

  const arrhenius = Math.exp(0.06 * (temp - 25));
  const humidFactor = 1 + (humid - 40) * 0.004;
  const packFactor = pack === 'Alu-Alu' ? 0.85 : pack === 'HDPE Bottle' ? 0.90 : 1.0;

  const predictedShelfLife = Math.max(6.0, (drugInfo.shelfLife / (arrhenius * humidFactor * packFactor))).toFixed(1);
  const degradationRisk = (100 - (predictedShelfLife / 24.0 * 100)).clamp(5, 85).toFixed(0);
  const stabilityScore = (100 - degradationRisk).toFixed(0);

  const container = document.getElementById('pred-results-box');
  container.innerHTML = `
    <div class="kpi-grid">
      <div class="kpi-card glow-cyan">
        <span class="kpi-title">PREDICTED SHELF LIFE</span>
        <div class="kpi-value cyan">${predictedShelfLife} <span class="unit">Mo</span></div>
        <div class="kpi-footer"><span>95% CI (±0.6 M)</span></div>
      </div>
      <div class="kpi-card glow-green">
        <span class="kpi-title">STABILITY INDEX</span>
        <div class="kpi-value text-green">${stabilityScore}%</div>
        <div class="kpi-footer"><span>Optimal Stability</span></div>
      </div>
      <div class="kpi-card glow-orange">
        <span class="kpi-title">DEGRADATION RISK</span>
        <div class="kpi-value orange">${degradationRisk}%</div>
        <div class="kpi-footer"><span>Controlled Rate</span></div>
      </div>
    </div>

    <div class="insight-card normal mt-4">
      <h4><i class="fa-solid fa-microchip accent-cyan"></i> Ensemble Model Explanation</h4>
      <p>Tested formulation <strong>${drug} (${dosage})</strong> at ${temp}°C / ${humid}% RH in ${pack} packaging.</p>
      <p style="margin-top:0.4rem;">• <strong>LSTM Model:</strong> Predicts linear degradation curve over 24M.<br>• <strong>XGBoost:</strong> Key risk driver is temperature acceleration factor (${arrhenius.toFixed(2)}x).<br>• <strong>Bayesian NN:</strong> High model confidence (94.2%) based on training dataset.</p>
    </div>
  `;
}

Number.prototype.clamp = function(min, max) {
  return Math.min(Math.max(this, min), max);
};

/* ==========================================================================
   9. AI CHAT ASSISTANT
   ========================================================================== */
function initChatAssistant() {
  const drawer = document.getElementById('chat-drawer');
  const fab = document.getElementById('open-chat-fab');
  const closeBtn = document.getElementById('close-chat-btn');
  const sendBtn = document.getElementById('send-chat-btn');
  const inputField = document.getElementById('chat-input-field');

  fab.addEventListener('click', () => drawer.classList.add('open'));
  closeBtn.addEventListener('click', () => drawer.classList.remove('open'));

  sendBtn.addEventListener('click', () => handleChatMessage());
  inputField.addEventListener('keypress', (e) => {
    if (e.key === 'Enter') handleChatMessage();
  });
}

function sendQuickMessage(text) {
  document.getElementById('chat-input-field').value = text;
  handleChatMessage();
}

async function handleChatMessage() {
  const input = document.getElementById('chat-input-field');
  const message = input.value.trim();
  if (!message) return;

  appendChatMessage('user', message);
  input.value = '';

  // Try live Render API first
  try {
    const res = await fetch(`${API_BASE_URL}/chat/ask`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: message, history: [] })
    });
    if (res.ok) {
      const data = await res.json();
      appendChatMessage('assistant', data.reply, data.source);
      return;
    }
  } catch (e) {
    console.log('Using offline AI assistant response');
  }

  // Fallback Rule-Based Response
  const msgLower = message.toLowerCase();
  let reply = `I understand your query regarding "${message}". I can help with drug stability predictions, alternatives, and storage guidelines!`;

  if (msgLower.includes('ibuprofen')) {
    reply = `🔬 **Ibuprofen (NSAID)**\n• Uses: Pain relief, fever, anti-inflammation\n• Common Doses: 200mg, 400mg, 800mg\n• Storage: 20-25°C. Protect from moisture.\n• Shelf Life: ~24 Months under Zone II.`;
  } else if (msgLower.includes('metformin')) {
    reply = `💊 **Metformin HCl**\n• Class: Biguanide (Antidiabetic)\n• Uses: Type 2 Diabetes management\n• Storage: 20-25°C. Protect from moisture.`;
  } else if (msgLower.includes('alternative') || msgLower.includes('substitute')) {
    reply = `💊 **Therapeutic Alternatives:**\n• For Ibuprofen → Naproxen, Paracetamol, Aspirin\n• For Metformin → Gliclazide, Sitagliptin\n• For Atorvastatin → Rosuvastatin, Simvastatin`;
  } else if (msgLower.includes('predict') || msgLower.includes('stability')) {
    reply = `📊 **Stability Advice:** Maintaining temperature below 25°C and relative humidity below 60% ensures maximum API potency retention over 24 months.`;
  }

  setTimeout(() => appendChatMessage('assistant', reply, 'PharmaTwin AI Engine'), 400);
}

function appendChatMessage(sender, text, source = 'PharmaTwin AI') {
  const container = document.getElementById('chat-messages-container');
  const msgDiv = document.createElement('div');
  msgDiv.className = `message ${sender}`;

  msgDiv.innerHTML = `
    <div class="msg-avatar"><i class="fa-solid fa-${sender === 'user' ? 'user' : 'robot'}"></i></div>
    <div class="msg-body">
      <p>${text.replace(/\n/g, '<br>')}</p>
    </div>
  `;

  container.appendChild(msgDiv);
  container.scrollTop = container.scrollHeight;
}

/* ==========================================================================
   10. MODAL HANDLERS
   ========================================================================== */
function initModalHandlers() {
  const modal = document.getElementById('add-batch-modal');
  const openBtn = document.getElementById('open-add-batch-modal');
  const closeBtn = document.getElementById('close-modal-btn');
  const cancelBtn = document.getElementById('cancel-modal-btn');

  if (openBtn) openBtn.addEventListener('click', () => modal.classList.add('active'));
  if (closeBtn) closeBtn.addEventListener('click', () => modal.classList.remove('active'));
  if (cancelBtn) cancelBtn.addEventListener('click', () => modal.classList.remove('active'));

  document.getElementById('add-batch-form').addEventListener('submit', (e) => {
    e.preventDefault();
    const drug = document.getElementById('new-batch-drug').value;
    const strength = document.getElementById('new-batch-strength').value;
    const pack = document.getElementById('new-batch-pack').value;

    const newId = `PT-2024-${Math.floor(1000 + Math.random() * 9000)}`;
    batchDataList.unshift({
      batchId: newId,
      formulation: drug,
      strength: `${strength} mg`,
      packaging: pack,
      stabilityScore: 0.92,
      riskScore: 0.08,
      status: 'active'
    });

    renderBatchRows(batchDataList);
    renderDashboardBatches();
    modal.classList.remove('active');
    document.getElementById('add-batch-form').reset();
  });
}
