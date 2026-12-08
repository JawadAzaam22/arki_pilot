
- [ ] New feature  - [ ] Bug fix  - [ ] Documentation  - [ ] Infra/CI  - [ ] Data/catalog

- [ ] `python -m pytest -q` passes locally
- [ ] `ruff check .` is clean
- [ ] I added/updated a test covering the change (required for any change in `app/services/`)
- [ ] If I changed `models.py`: I attached an Alembic migration and notified the team
- [ ] If I changed the API response shape or `explain()`: I updated the UI and docs and did not delete an existing field
- [ ] If I changed an agronomic YAML file: I cited the reference/source of the number in the description
- [ ] No secrets, `.env`, or `.db` files (CI checks this)
