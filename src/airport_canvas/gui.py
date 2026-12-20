"""Airport Canvas native PySide6 desktop entry."""
from qt_app21 import AirportApp,main
if __name__=="__main__":
    import multiprocessing
    multiprocessing.freeze_support()  # geometry worker processes in the packaged build
    main()
