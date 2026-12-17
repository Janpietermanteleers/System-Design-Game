from main import main


def test_main_prints_greeting(capsys):
    main()
    assert "Goodbye" in capsys.readouterr().out
