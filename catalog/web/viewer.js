import * as THREE from "three";
import { STLLoader } from "/vendor/STLLoader.js";
import { OrbitControls } from "/vendor/OrbitControls.js";

export function inspect(container, bytes, onContextLost) {
  const geometry = new STLLoader().parse(bytes);
  // STL facets are independent triangles; derive normals from their vertices.
  geometry.computeVertexNormals();
  geometry.computeBoundingSphere();
  const sphere = geometry.boundingSphere;
  if (!sphere || !Number.isFinite(sphere.radius) || sphere.radius <= 0) {
    geometry.dispose();
    throw new Error("This STL has no viewable mesh.");
  }
  geometry.translate(-sphere.center.x, -sphere.center.y, -sphere.center.z);
  geometry.rotateX(-Math.PI / 2); // STL print files commonly use a Z-up build plate.
  let renderer, material, controls, observer;
  function dispose() {
    observer?.disconnect();
    controls?.dispose();
    geometry.dispose();
    material?.dispose();
    if (renderer) {
      const canvas = renderer.domElement;
      canvas.removeEventListener("webglcontextlost", onContextLost);
      renderer.dispose();
      renderer.forceContextLoss();
      canvas.remove();
    }
  }
  try {
    renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setClearColor(0xe6e9df);
    const canvas = renderer.domElement;
    canvas.tabIndex = 0;
    canvas.setAttribute(
      "aria-label",
      "3D part. Drag or use arrow keys to rotate; use plus or minus to zoom.",
    );
    canvas.addEventListener("webglcontextlost", onContextLost);
    container.append(canvas);
    const scene = new THREE.Scene();
    material = new THREE.MeshStandardMaterial({
      color: 0x619d86,
      roughness: 0.72,
      side: THREE.DoubleSide,
    });
    const mesh = new THREE.Mesh(geometry, material);
    scene.add(mesh, new THREE.HemisphereLight(0xffffff, 0xb7bdad, 1.9));
    const light = new THREE.DirectionalLight(0xfff5de, 2.6);
    light.position.set(-3, 5, 4);
    scene.add(light);
    const r = sphere.radius;
    const camera = new THREE.PerspectiveCamera(39, 1, r / 100, r * 100);
    controls = new OrbitControls(camera, canvas);
    controls.minDistance = r * 0.35;
    controls.maxDistance = r * 18;

    const draw = () => renderer.render(scene, camera);
    controls.addEventListener("change", draw);
    function reset() {
      const fit = Math.max(1, 1 / camera.aspect);
      camera.position
        .set(1.3, 0.9, 1.8)
        .normalize()
        .multiplyScalar(r * 3.4 * fit);
      controls.target.set(0, 0, 0);
      controls.update();
      draw();
    }
    function resize() {
      if (!container.clientHeight || !container.clientWidth) return;
      renderer.setSize(container.clientWidth, container.clientHeight, false);
      camera.aspect = container.clientWidth / container.clientHeight;
      camera.updateProjectionMatrix();
      draw();
    }
    observer = new ResizeObserver(resize);
    observer.observe(container);
    resize();
    reset();
    canvas.onkeydown = (event) => {
      const orbit = new THREE.Spherical().setFromVector3(
        camera.position.clone().sub(controls.target),
      );
      switch (event.key) {
        case "ArrowLeft":
          orbit.theta -= 0.15;
          break;
        case "ArrowRight":
          orbit.theta += 0.15;
          break;
        case "ArrowUp":
          orbit.phi -= 0.15;
          break;
        case "ArrowDown":
          orbit.phi += 0.15;
          break;
        case "+":
        case "=":
          orbit.radius /= 1.15;
          break;
        case "-":
          orbit.radius *= 1.15;
          break;
        default:
          return;
      }
      event.preventDefault();
      orbit.makeSafe();
      orbit.radius = THREE.MathUtils.clamp(
        orbit.radius,
        controls.minDistance,
        controls.maxDistance,
      );
      camera.position.setFromSpherical(orbit).add(controls.target);
      controls.update();
    };
    return { triangles: geometry.attributes.position.count / 3, reset, dispose };
  } catch (error) {
    dispose();
    throw error;
  }
}
