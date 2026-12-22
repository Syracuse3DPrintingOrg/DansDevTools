"""What goes wrong with things that were kept. Apart from the code that keeps them, which loads numpy."""


class RecordError(ValueError):
    pass


class ShelfError(ValueError):
    pass


class ImportProblem(ValueError):
    pass
