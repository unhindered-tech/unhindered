from .cli import main

if __name__ == "__main__":      # the hand worker process (spawn) imports this module again: no second app
    main()
