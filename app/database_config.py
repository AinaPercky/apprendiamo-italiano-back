"""Environment-aware database target selection with fail-closed Preview isolation."""

from collections.abc import Mapping


def resolve_database_urls(
    environ: Mapping[str, str],
    *,
    default_primary: str | None = None,
) -> tuple[str | None, str | None, bool]:
    """Return (primary URL, secondary URL, is_isolated_preview).

    Vercel Preview must never fall back to production DATABASE_URL or mirror
    writes to SUPABASE_DATABASE_URL. Outside Preview, preserve the existing
    primary/secondary configuration and optional local default.
    """
    if environ.get("VERCEL_ENV", "").strip().lower() == "preview":
        staging_url = environ.get("STAGING_DATABASE_URL", "").strip()
        if not staging_url:
            raise RuntimeError(
                "STAGING_DATABASE_URL is required for Vercel Preview; refusing to use a non-staging database."
            )
        return staging_url, None, True

    primary_url = environ.get("DATABASE_URL") or default_primary
    secondary_url = environ.get("SUPABASE_DATABASE_URL") or None
    return primary_url, secondary_url, False
