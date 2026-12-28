class MGMWeatherError(Exception):
    """MGM istemcisiyle ilgili tüm hatalar için temel sınıf."""


class MGMYerBulunamadiError(MGMWeatherError):
    """Verilen il/ilçe adı bilinen bir yerle eşleşmediğinde fırlatılır."""


class MGMCircuitOpenError(MGMWeatherError):
    """Circuit breaker açıkken MGM'ye istek atlanınca fırlatılır."""

