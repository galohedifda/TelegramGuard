import time
from bot import ApiError, main

if __name__ == "__main__":
    while True:
        try:
            main()
        except ApiError as exc:
            info = exc.args[0]
            print(info.get("description", "Telegram error"), flush=True)
            time.sleep(max(30, info.get("parameters", {}).get("retry_after", 0)))
        except SystemExit as exc:
            print(str(exc), flush=True)
            time.sleep(60)
        except OSError:
            print("Connection unavailable, retrying", flush=True)
            time.sleep(30)
