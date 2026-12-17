from main import main


def test_main_prints_greeting(capsys):
    main()
    assert "Hello" in capsys.readouterr().out
