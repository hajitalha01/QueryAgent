# QueryAgent – Frontend

Static HTML/CSS/JS app in `frontend/` (no build step).

## Run
    python -m http.server 8080 --directory frontend      # or: npm start
    # open http://localhost:8080  (redirects to the login page)

Any static server works (e.g. VS Code Live Server on `frontend/`).

## Test (optional)
    npm install && npx playwright install chromium && npm test

## Structure
    frontend/
      index.html            -> redirects to pages/login.html
      pages/                10 pages
      css/base|components|pages, css/responsive.css
      js/shared|pages
      assets/icons
    tests/smoke.cjs         automated browser checks
