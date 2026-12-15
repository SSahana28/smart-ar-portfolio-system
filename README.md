# Smart AR-Based Interactive Business Card and Professional Portfolio System

## Key Features
- **Entrance Sign-In & Individual Profiles (`/`, `/account`)**: Admin account (`ssahana932005@gmail.com`) and custom user registration with isolated studios, RBAC `/admin` portal, and navbar account indicator.
- **8-Module Portfolio Layer (`/card/<id>`)**: Profile & Bio, Core Tech Stack Skills, Selected Projects & Demos, Resume URL/PDF + Highlights, Interactive 3D Asset Canvas (`polyhedron`, `torus`, `cube`, `dna`) + Intro Video, and Contact / `.vcf` export with explicit return-to-card navigation.
- **Privacy & Security Gate (`NFR-08`)**: Per-card Access PIN protection (`1234` for seeded Admin card `AR101`) with brute-force throttling.
- **WebAR Scanner (`/scanner`)**: Live camera QR/target scanner with image upload & manual ID fallbacks (`FR-12`).
- **Phase–I Blueprint & Phase–II Unity C# Bridge (`/blueprint`, `unity_phase2/ARPortfolioClient.cs`)**: System architecture, `PT-01`–`PT-10` matrix, and Unity/Vuforia C# integration script.

## Run Locally
```powershell
.venv\Scripts\python.exe app.py
```
Open `https://smart-ar-portfolio-system.vercel.app/`
