def test_packages():
    import blower_control
    import optidrive_e3

    assert blower_control.__name__ != optidrive_e3.__name__
