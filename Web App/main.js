import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { DRACOLoader } from 'three/addons/loaders/DRACOLoader.js';
import { RGBELoader } from 'three/addons/loaders/RGBELoader.js';

// ── DOM refs ──────────────────────────────────────────────────────────────────
const canvas        = document.getElementById('canvas');
const fileInput     = document.getElementById('file-input');
const btnReset      = document.getElementById('btn-reset-camera');
const btnGrid       = document.getElementById('btn-toggle-grid');
const btnWireframe  = document.getElementById('btn-toggle-wireframe');
const btnInfo       = document.getElementById('btn-toggle-info');
const infoPanel     = document.getElementById('info-panel');
const dropOverlay   = document.getElementById('drop-overlay');
const hint          = document.getElementById('hint');
const loading       = document.getElementById('loading');
const animControls  = document.getElementById('anim-controls');
const envSlider     = document.getElementById('env-intensity');
const envVal        = document.getElementById('env-intensity-val');
const dirSlider     = document.getElementById('dir-intensity');
const dirVal        = document.getElementById('dir-intensity-val');
const bgColorPicker = document.getElementById('bg-color');

// ── Scene setup ───────────────────────────────────────────────────────────────
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.setSize(window.innerWidth, window.innerHeight);
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1;
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;

const scene  = new THREE.Scene();
scene.background = new THREE.Color('#1a1a2e');

const camera = new THREE.PerspectiveCamera(45, window.innerWidth / window.innerHeight, 0.001, 1000);
camera.position.set(3, 2, 5);

const controls = new OrbitControls(camera, canvas);
controls.enableDamping = true;
controls.dampingFactor = 0.06;
controls.minDistance   = 0.01;
controls.maxDistance   = 500;

// ── Lighting ──────────────────────────────────────────────────────────────────
const ambientLight = new THREE.AmbientLight(0xffffff, 0.4);
scene.add(ambientLight);

const dirLight = new THREE.DirectionalLight(0xffffff, 2);
dirLight.position.set(5, 8, 5);
dirLight.castShadow = true;
dirLight.shadow.mapSize.set(2048, 2048);
dirLight.shadow.camera.near = 0.1;
dirLight.shadow.camera.far  = 100;
scene.add(dirLight);

const fillLight = new THREE.DirectionalLight(0x8090ff, 0.5);
fillLight.position.set(-5, 2, -5);
scene.add(fillLight);

// Shadow-catching ground plane (invisible until a model is loaded)
const groundMat  = new THREE.ShadowMaterial({ opacity: 0.25 });
const groundMesh = new THREE.Mesh(new THREE.PlaneGeometry(200, 200), groundMat);
groundMesh.rotation.x = -Math.PI / 2;
groundMesh.receiveShadow = true;
groundMesh.visible = false;
scene.add(groundMesh);

// ── Grid helper ───────────────────────────────────────────────────────────────
const gridHelper = new THREE.GridHelper(20, 40, 0x444466, 0x2a2a44);
gridHelper.visible = false;
scene.add(gridHelper);

// ── Loaders ───────────────────────────────────────────────────────────────────
const dracoLoader = new DRACOLoader();
dracoLoader.setDecoderPath('https://cdn.jsdelivr.net/npm/three@0.165.0/examples/jsm/libs/draco/');

const gltfLoader = new GLTFLoader();
gltfLoader.setDRACOLoader(dracoLoader);

// Load a simple neutral HDR environment (data-URI neutral grey)
// We'll use a plain color env for simplicity and let users see real PBR results
scene.environment = null; // will be set after RGBE load or fallback

// Try to load a lightweight online HDR for environment lighting
const rgbeLoader = new RGBELoader();
rgbeLoader.load(
  'https://dl.polyhaven.org/file/ph-assets/HDRIs/hdr/1k/moonlit_golf_1k.hdr',
  (texture) => {
    texture.mapping = THREE.EquirectangularReflectionMapping;
    scene.environment = texture;
    if (renderer.domElement) renderer.render(scene, camera);
  },
  undefined,
  () => {
    // Fallback: plain white env
    const pmremGenerator = new THREE.PMREMGenerator(renderer);
    pmremGenerator.compileEquirectangularShader();
    scene.environment = pmremGenerator.fromScene(new THREE.RoomEnvironment()).texture;
    pmremGenerator.dispose();
  }
);

// ── State ─────────────────────────────────────────────────────────────────────
let currentModel    = null;
let mixer           = null;
let animations      = [];
let activeClipIndex = -1;
let wireframeOn     = false;
const clock         = new THREE.Clock();

// Camera defaults to restore
let defaultCamPos    = new THREE.Vector3();
let defaultCamTarget = new THREE.Vector3();

// ── Load model ────────────────────────────────────────────────────────────────
function loadModel(file) {
  setLoading(true);

  const url = URL.createObjectURL(file);
  const ext = file.name.split('.').pop().toLowerCase();

  gltfLoader.load(
    url,
    (gltf) => {
      // Dispose previous
      if (currentModel) {
        scene.remove(currentModel);
        currentModel.traverse((child) => {
          if (child.isMesh) {
            child.geometry.dispose();
            if (Array.isArray(child.material)) {
              child.material.forEach(m => m.dispose());
            } else {
              child.material.dispose();
            }
          }
        });
      }

      const model = gltf.scene;
      scene.add(model);
      currentModel = model;

      // Enable shadows
      model.traverse((child) => {
        if (child.isMesh) {
          child.castShadow    = true;
          child.receiveShadow = true;
        }
      });

      // Fit camera to model
      fitCameraToModel(model);

      // Ground plane at model base
      const box    = new THREE.Box3().setFromObject(model);
      const minY   = box.min.y;
      groundMesh.position.y = minY;
      groundMesh.visible    = true;

      // Grid at ground level
      gridHelper.position.y = minY;

      // Animations
      mixer      = new THREE.AnimationMixer(model);
      animations = gltf.animations || [];
      buildAnimControls(animations);

      // Info panel
      updateInfoPanel(file, ext, model, gltf);

      URL.revokeObjectURL(url);
      setLoading(false);
      hint.classList.add('hidden');
    },
    undefined,
    (err) => {
      console.error('GLTFLoader error:', err);
      setLoading(false);
      alert(`Failed to load model: ${err.message}`);
      URL.revokeObjectURL(url);
    }
  );
}

// ── Camera fitting ────────────────────────────────────────────────────────────
function fitCameraToModel(model) {
  const box    = new THREE.Box3().setFromObject(model);
  const size   = box.getSize(new THREE.Vector3());
  const center = box.getCenter(new THREE.Vector3());

  const maxDim = Math.max(size.x, size.y, size.z);
  const fov    = camera.fov * (Math.PI / 180);
  let   dist   = Math.abs(maxDim / Math.sin(fov / 2)) * 0.8;
  dist = Math.max(dist, maxDim * 1.5);

  camera.near = dist * 0.001;
  camera.far  = dist * 100;
  camera.updateProjectionMatrix();

  camera.position.set(
    center.x + dist * 0.6,
    center.y + dist * 0.4,
    center.z + dist
  );
  controls.target.copy(center);
  controls.update();

  // Store defaults
  defaultCamPos.copy(camera.position);
  defaultCamTarget.copy(controls.target);
}

function resetCamera() {
  camera.position.copy(defaultCamPos);
  controls.target.copy(defaultCamTarget);
  controls.update();
}

// ── Wireframe toggle ──────────────────────────────────────────────────────────
function toggleWireframe() {
  wireframeOn = !wireframeOn;
  btnWireframe.classList.toggle('active', wireframeOn);
  if (!currentModel) return;
  currentModel.traverse((child) => {
    if (child.isMesh) {
      const mats = Array.isArray(child.material) ? child.material : [child.material];
      mats.forEach(m => { m.wireframe = wireframeOn; });
    }
  });
}

// ── Animation controls ────────────────────────────────────────────────────────
function buildAnimControls(clips) {
  animControls.innerHTML = '';
  if (clips.length === 0) {
    animControls.innerHTML = '<span style="color:var(--text-muted);font-size:11px">No animations</span>';
    return;
  }
  clips.forEach((clip, i) => {
    const btn = document.createElement('button');
    btn.className = 'anim-btn';
    btn.innerHTML = `<span class="anim-dot"></span>${clip.name || `Animation ${i + 1}`} <span style="margin-left:auto;color:var(--text-muted)">${clip.duration.toFixed(2)}s</span>`;
    btn.addEventListener('click', () => toggleAnimation(i, btn, clip));
    animControls.appendChild(btn);
  });
}

function toggleAnimation(index, btn, clip) {
  if (!mixer) return;

  // Stop all
  mixer.stopAllAction();
  document.querySelectorAll('.anim-btn').forEach(b => b.classList.remove('playing'));

  if (activeClipIndex === index) {
    activeClipIndex = -1;
    return;
  }

  activeClipIndex = index;
  btn.classList.add('playing');
  const action = mixer.clipAction(clip);
  action.reset().play();
}

// ── Model info ────────────────────────────────────────────────────────────────
function updateInfoPanel(file, ext, model, gltf) {
  let meshCount    = 0;
  let vertexCount  = 0;
  let triCount     = 0;
  const materials  = new Set();
  const textures   = new Set();

  model.traverse((child) => {
    if (child.isMesh) {
      meshCount++;
      const geo = child.geometry;
      if (geo.index) {
        triCount    += geo.index.count / 3;
        vertexCount += geo.attributes.position.count;
      } else if (geo.attributes.position) {
        triCount    += geo.attributes.position.count / 3;
        vertexCount += geo.attributes.position.count;
      }
      const mats = Array.isArray(child.material) ? child.material : [child.material];
      mats.forEach(m => {
        materials.add(m.uuid);
        ['map','normalMap','roughnessMap','metalnessMap','emissiveMap','aoMap'].forEach(key => {
          if (m[key]) textures.add(m[key].uuid);
        });
      });
    }
  });

  const box  = new THREE.Box3().setFromObject(model);
  const size = box.getSize(new THREE.Vector3());

  document.getElementById('info-file').textContent      = file.name;
  document.getElementById('info-format').textContent    = ext.toUpperCase();
  document.getElementById('info-meshes').textContent    = meshCount;
  document.getElementById('info-vertices').textContent  = vertexCount.toLocaleString();
  document.getElementById('info-triangles').textContent = Math.round(triCount).toLocaleString();
  document.getElementById('info-materials').textContent = materials.size;
  document.getElementById('info-textures').textContent  = textures.size;
  document.getElementById('info-animations').textContent = (gltf.animations || []).length;
  document.getElementById('info-bbox').textContent =
    `${size.x.toFixed(3)} × ${size.y.toFixed(3)} × ${size.z.toFixed(3)}`;

  // Auto-open info panel
  infoPanel.classList.remove('hidden');
  btnInfo.classList.add('active');
}

// ── Helpers ───────────────────────────────────────────────────────────────────
function setLoading(state) {
  loading.classList.toggle('hidden', !state);
}

// ── Event listeners ───────────────────────────────────────────────────────────
fileInput.addEventListener('change', (e) => {
  const file = e.target.files[0];
  if (file) loadModel(file);
  e.target.value = '';
});

btnReset.addEventListener('click', resetCamera);

btnGrid.addEventListener('click', () => {
  gridHelper.visible = !gridHelper.visible;
  btnGrid.classList.toggle('active', gridHelper.visible);
});

btnWireframe.addEventListener('click', toggleWireframe);

btnInfo.addEventListener('click', () => {
  infoPanel.classList.toggle('hidden');
  btnInfo.classList.toggle('active', !infoPanel.classList.contains('hidden'));
});

// Drag and drop
window.addEventListener('dragenter', (e) => {
  e.preventDefault();
  dropOverlay.classList.add('active');
});
dropOverlay.addEventListener('dragleave', (e) => {
  if (e.relatedTarget === null || !dropOverlay.contains(e.relatedTarget)) {
    dropOverlay.classList.remove('active');
  }
});
dropOverlay.addEventListener('dragover', (e) => e.preventDefault());
dropOverlay.addEventListener('drop', (e) => {
  e.preventDefault();
  dropOverlay.classList.remove('active');
  const file = e.dataTransfer.files[0];
  if (file) loadModel(file);
});

// Lighting sliders
envSlider.addEventListener('input', () => {
  const v = parseFloat(envSlider.value);
  scene.environmentIntensity = v;
  envVal.textContent = v.toFixed(1);
});

dirSlider.addEventListener('input', () => {
  const v = parseFloat(dirSlider.value);
  dirLight.intensity = v;
  dirVal.textContent = v.toFixed(1);
});

bgColorPicker.addEventListener('input', () => {
  scene.background = new THREE.Color(bgColorPicker.value);
  document.documentElement.style.setProperty('--bg', bgColorPicker.value);
});

// Resize
window.addEventListener('resize', () => {
  camera.aspect = window.innerWidth / window.innerHeight;
  camera.updateProjectionMatrix();
  renderer.setSize(window.innerWidth, window.innerHeight);
});

// ── Render loop ───────────────────────────────────────────────────────────────
function animate() {
  requestAnimationFrame(animate);
  const delta = clock.getDelta();
  if (mixer) mixer.update(delta);
  controls.update();
  renderer.render(scene, camera);
}
animate();
