def retry(fn, *, attempts, base, cap, sleep, rand, retry_on=(Exception,)):
    last = None
    for n in range(1, attempts + 1):
        try:
            return fn()
        except retry_on as e:
            last = e
            if n < attempts:
                sleep(min(cap, base * 2 ** (n - 1)) * rand())
    raise last
