# Chiriquí, S.A. — Tourism Web App Design Document

## 1. Project Overview

**Client:** Chiriquí, S.A. (Tourism Company)
**Course:** Ingeniería Web — Final Exam Project
**Stack:** Python Flask + Local Database (SQLite/PostgreSQL) + Supabase (cloud) + MongoDB (NoSQL replica)
**Goal:** A full CRUD web application for managing clients, promotions, providers, services, reservations, and transactions, with real-time database replication and a secure admin/client login system.

---

## 2. Design Principles & Skills Applied

This design applies the following UI/UX skills:

- **Visual Hierarchy:** Clear primary actions (book a tour, pay) vs. secondary actions (edit, delete).
- **Color Psychology:** Tropical greens and ocean blues to evoke Chiriquí's nature (Volcán Barú, Golfo de Chiriquí).
- **Consistency:** Reusable components (cards, buttons, forms, tables) across all modules.
- **Accessibility:** High contrast text, readable font sizes (min 16px), focus states on inputs.
- **Micro-interactions:** Hover states on cards, loading spinners on form submit, toast notifications.
- **Responsive Layout:** Mobile-first grid using CSS Grid/Flexbox, breakpoints at 768px and 1024px.

### Color Palette

| Token | Hex | Usage |
|---|---|---|
| `--primary` | `#0F766E` | Header, primary buttons, links |
| `--primary-dark` | `#115E59` | Hover states |
| `--accent` | `#F59E0B` | CTA buttons (Book, Pay), badges |
| `--bg` | `#F8FAFC` | Page background |
| `--surface` | `#FFFFFF` | Cards, modals |
| `--text` | `#1E293B` | Body text |
| `--muted` | `#64748B` | Secondary text |
| `--danger` | `#DC2626` | Delete actions, errors |
| `--success` | `#16A34A` | Confirmations |

### Typography

- **Headings:** `Poppins` (600/700) — friendly, modern.
- **Body:** `Inter` (400/500) — highly readable.
- **Fallback:** system-ui, sans-serif.

---

## 3. Visual Assets (Images to Create / Use)

To give the app life, the following images should be generated or sourced. Place them in `static/img/`.

### 3.1 Hero Image — Home Page

![Hero: Volcán Barú at sunrise with turquoise lake](static/img/hero-volcan-baru.jpg)

**Prompt for generation:** "Aerial view of Volcán Barú volcano at sunrise, Chiriquí Panama, turquoise lake in foreground, lush green cloud forest, warm golden light, photorealistic, wide banner 1920x600."

### 3.2 Tour Cards (Services Module)

![Tour: Golfo de Chiriquí island hopping](static/img/tour-golfo-chiriqui.jpg)

**Prompt:** "Island hopping boat tour in Golfo de Chiriquí, turquoise water, tropical islands, palm trees, sunny day, vibrant colors, 800x600."

![Tour: Volcán Barú hiking trail](static/img/tour-volcan-hike.jpg)

**Prompt:** "Hikers on a cloud forest trail near Volcán Barú summit, misty morning, green vegetation, backpackers, 800x600."

![Tour: Coffee farm Boquete](static/img/tour-boquete-coffee.jpg)

**Prompt:** "Coffee plantation tour in Boquete, Chiriquí, tourists picking coffee cherries, mountains in background, warm sunlight, 800x600."

### 3.3 Icons (SVG inline or static/img/icons/)

- `icon-client.svg` — user silhouette
- `icon-promo.svg` — tag/percent
- `icon-provider.svg` — truck/box
- `icon-service.svg` — map-pin
- `icon-admin.svg` — shield
- `icon-transaction.svg` — credit-card/receipt
- `icon-calendar.svg` — calendar
- `icon-duration.svg` — clock

### 3.4 Logo

![Chiriquí, S.A. logo](static/img/logo-chiriqui.svg)

**Prompt/Concept:** "Minimalist logo: a green mountain peak inside a circle, with a small blue wave at the bottom, text 'Chiriquí, S.A.' in Poppins SemiBold, teal and amber colors."

### 3.5 Empty State Illustrations

- `empty-reservations.svg` — a simple calendar with a leaf.
- `empty-transactions.svg` — a receipt with a magnifying glass.

---

## 4. Local Database Design (Phase 1 — Development)

For local development, use **SQLite** (zero-config, file-based) or **PostgreSQL** (matches Supabase later). The schema below is written for PostgreSQL but is SQLite-compatible with minor type changes.

### 4.1 Entity-Relationship Overview
