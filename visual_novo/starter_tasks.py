"""Three onboarding task templates for the live JARVIS galaxy.

These are visual starter cards, not scheduled or running jobs. Selecting one
prefills the command field so the user can review and explicitly start it.
"""


def default_starter_tasks() -> list[dict]:
    return [
        {
            "t": "Gerar resumo semanal das notícias",
            "tag": "Pesquisa",
            "due": "Hoje · 18:00",
            "pr": 1,
            "st": 0,
            "pg": 0.0,
            "starter": True,
            "starter_prompt": (
                "Pesquise as notícias mais relevantes da semana no Brasil e no mundo. "
                "Prepare um resumo organizado por temas, com fontes e links."
            ),
        },
        {
            "t": "Organizar a pasta de downloads",
            "tag": "Arquivos",
            "due": "Amanhã",
            "pr": 0,
            "st": 0,
            "pg": 0.0,
            "starter": True,
            "starter_prompt": (
                "Analise minha pasta Downloads, identifique arquivos repetidos e "
                "proponha uma organização por tipo. Não mova nem apague nada sem me mostrar o plano."
            ),
        },
        {
            "t": "Configurar uma voz feminina para o JARVIS",
            "tag": "Voz",
            "due": "Sem prazo",
            "pr": 0,
            "st": 0,
            "pg": 0.0,
            "starter": True,
            "starter_prompt": (
                "Verifique as opções de voz disponíveis no JARVIS e me mostre como "
                "configurar uma voz feminina. Não altere a configuração sem me explicar."
            ),
        },
    ]
