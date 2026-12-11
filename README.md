# Smart AR-Based Interactive Business Card and Professional Portfolio System

**PESCE Mandya • 7th Semester, Dept. of CS&E (DS)**

## Features Aligned with Phase–I Report Presentation
- **Entrance Sign-In & Individual Profiles (`/`, `/account`)**: Admin account (`S Sahana / AR101`) and custom user registration with isolated studios, RBAC `/admin` portal, and navbar account indicator.
- **8-Module Portfolio Layer (`/card/<id>`)**: Profile & Bio, Core Tech Stack Skills, Selected Projects & Demos, Resume URL/PDF + Highlights, Interactive 3D Asset Canvas (`polyhedron`, `torus`, `cube`, `dna`) + Intro Video, and Contact / `.vcf` export with explicit return-to-card navigation.
- **Privacy & Security Gate (`NFR-08`)**: Per-card Access PIN protection (`1234` for seeded team cards `AR101`–`AR104`) with brute-force throttling.
- **WebAR Scanner (`/scanner`)**: Live camera QR/target scanner with image upload & manual ID fallbacks (`FR-12`).
- **Phase–I Blueprint & Phase–II Unity C# Bridge (`/blueprint`, `unity_phase2/ARPortfolioClient.cs`)**: System architecture, `PT-01`–`PT-10` matrix, and Unity/Vuforia C# integration script.

## Run Locally
```powershell
.venv\Scripts\python.exe app.py
```
Open `http://127.0.0.1:5055`
