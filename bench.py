import httpx, time, statistics as st
c = httpx.Client(base_url="http://localhost:8000", follow_redirects=True)
c.post("/login", data={"email": "b@example.com", "password": "Passw0rdXY"})
c.post("/title/movie/603/watchlist")
pages = [("Головна", "/"), ("Пошук за назвою", "/search?q=матриця"),
         ("Пошук за режисером", "/search?q=нолан"),
         ("Пошук з фільтрами", "/search?year_from=2000&min_rating=7"),
         ("Картка тайтла", "/title/movie/603"),
         ("Рекомендації", "/recommendations"), ("Обране", "/watchlist")]
for n, u in pages:
    t = []
    for _ in range(100):
        s = time.perf_counter(); r = c.get(u); t.append((time.perf_counter() - s) * 1000)
    t.sort()
    print(f"{n:22} {r.status_code}  avg {st.mean(t):5.1f}  p95 {t[94]:5.1f}  max {t[-1]:5.1f} мс")
