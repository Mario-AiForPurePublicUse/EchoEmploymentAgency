# Future GPU providers (NVIDIA Audio2Face)

**Nothing of this is installed or connected.** No NVIDIA driver, CUDA, TensorRT or Audio2Face was installed, no computer of the owner's was touched, and the Face Engine runs without any of it. This page records what would be needed so the decision can be made later.

## What exists now

- A provider contract (`web/engine/provider.js`, [integration](integration.md)) that a different renderer can fill.
- `audio2face`, registered as a provider that is **not available**: `requires: {gpu: "nvidia"}`, `available()` returns the reason (no NVIDIA GPU computing resource is connected and Audio2Face is not installed), and `create()` throws `ProviderUnavailable` with it.
- In Visual Appearance it is listed and greyed out with that reason. The server refuses `{"provider": "audio2face"}` with the same words, so no setting can select it until it is qualified.

## What would have to be true first

1. **A GPU computing resource, registered with Echo.** An NVIDIA computer (Windows or Linux) approved as a resource through Administration, Computing, running a worker that connects out to Echo through the device bridge like the reference worker. Echo's scheduler places the work; the Face Engine adds no scheduler. The employee's `resources` list must name it, and its privacy setting (`local_only`) must allow the placement.
2. **Audio2Face installed on that computer, by the owner.** NVIDIA publishes two different things, with different requirements; read the one for the version chosen, because they change. As listed when this was written (2026-11-30, from the pages named below; not tested here):
   - **Audio2Face-3D SDK** (GitHub): Windows 10 or 11, or Linux (Ubuntu 20.04 or later); an NVIDIA GPU with CUDA 12.8 or later (12.9 recommended; below 13.0 for the build); TensorRT 10.13 or later and below 11.0; 8 GB of memory or more, 4 GB of GPU memory recommended; 10 GB of disk. On Windows the `CUDA_PATH` and `TENSORRT_ROOT_DIR` variables are set before running its samples. A Python 3.8 to 3.10 prerequisite is listed for its tooling.
   - **Audio2Face-3D microservice** (NVIDIA ACE, a container): Ubuntu 24.04, CUDA 12.8 or later and below 13.0, an R570 driver or newer (R580 recommended), TensorRT 10.13 or later (inside the container), and GPU memory of about 9 GB plus 0.15 GB per stream for its diffusion models; no multi-GPU support. NVIDIA's own optimized configurations list 24 GB data-centre GPUs.

   None of this is a requirement of Echo or of Open Bot Avatar, and standard employees keep using Open Bot Avatar indefinitely. Sources: [Audio2Face-3D SDK README](https://raw.githubusercontent.com/NVIDIA/Audio2Face-3D-SDK/main/README.md), [microservice support matrix](https://docs.nvidia.com/ace/audio2face-3d-microservice/2.0/text/support-matrix.html), [model card](https://build.nvidia.com/nvidia/audio2face-3d/modelcard).
3. **A 3D character that Audio2Face can drive, separately generated and approved.** Open Bot Avatar's definitions are a silhouette and a pair of eyes. They do not convert into a face model with a mouth, and nothing here pretends they do. An advanced representation needs its own assets, and its own approval.
4. **A way for its output to reach the viewer.** Audio2Face produces facial animation data or rendered frames, not browser drawing. Either the data is streamed to a browser renderer of that character (a new provider of kind animated), or encoded video is delivered (a provider whose instance is a video element: a different thing from a client-rendered face, see [integration](integration.md)). Both need a transport and a bounded budget that Echo does not have today.
5. **A new provider, behind the same interface,** with its own tests, and a qualification run recorded like this one.

## What must not change when it arrives

- The employee's **permanent character and identity.** The advanced representation is an additional presentation; the Open Bot Avatar face stays, still serves as the fallback and the portrait, and its history stays available. Nothing replaces it without the approval a replacement needs.
- **Allocation is independent of rank.** Who gets a GPU provider is an owner's decision about resources, recorded as such; it is never derived from an employee's permissions, and an employee's permissions are never derived from the quality of its face.
- **Faces are not jobs until a provider needs the GPU.** Open Bot Avatar costs the viewer's own computer and appears in no registry. A GPU provider does, and would then be a job under the existing scheduler, leases, budgets and emergency stop.

## Candidates for the first employee

The primary project manager (Claude Krish) or another employee the owner names. That is a decision for the owner; the interface does not depend on it.
