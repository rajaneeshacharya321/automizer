from pcbridge import patching


def test_blank_last_context_line_before_end_of_file_is_kept():
    patch = "*** Begin Patch\n*** Update File: a.txt\n@@\n-x\n+y\n\n*** End of File\n*** End Patch"
    [op] = patching.parse(patch)
    assert op.hunks[0].lines == [("-", "x"), ("+", "y"), (" ", "")]
    assert patching.apply("x\n\nz\nx\n\n", op.hunks, "a.txt") == "x\n\nz\ny\n\n"


def test_a_blank_line_between_sections_is_allowed_after_add_file():
    patch = "*** Begin Patch\n*** Add File: a.txt\n+one\n\n*** Delete File: b.txt\n*** End Patch"
    add, delete = patching.parse(patch)
    assert add.content == "one\n"
    assert delete.path == "b.txt"
