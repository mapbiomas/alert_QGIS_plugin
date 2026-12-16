# -*- coding: utf-8 -*-
"""Information notices shown inside the plugin, per country."""

NOTICE_BY_COUNTRY = {
    "BR": {
        "version": "2026-07-30-1",
        "url": "https://alerta.mapbiomas.org/nota-informativa/",
        "html": """
            <h2>Nota informativa — Brasil</h2>
            <p>O MapBiomas Alerta é um sistema de validação e refinamento de
            alertas de desmatamento e perda de vegetação nativa com imagens
            de satélite de alta resolução.</p>
            <p><b>Importante:</b> os alertas são dados técnicos e objetivos.
            O MapBiomas não avalia legalidade, responsabilidade ou restrições
            relacionadas aos eventos publicados. Essa avaliação compete aos
            órgãos públicos e às instituições que utilizam os dados.</p>
            <p>A data de detecção corresponde ao registro do sistema provedor
            e pode não representar o momento exato do evento. Os dados do ano
            corrente são parciais e podem ser atualizados.</p>
            <p>As bases territoriais, autorizações, embargos e cadastros podem
            ter períodos de atualização e limitações próprias. Confirme essas
            informações nas fontes oficiais antes de tomar decisões.</p>
        """,
    },
    "BO": {
        "version": "2026-07-30-1",
        "url": "https://bolivia.alerta.mapbiomas.org/nota-informativa/",
        "html": """
            <h2>Nota informativa — Bolivia</h2>
            <p>MapBiomas Alerta Bolivia valida y refina alertas de
            deforestación y pérdida de vegetación natural mediante imágenes
            satelitales de alta resolución.</p>
            <p><b>Importante:</b> los datos publicados son técnicos.
            MapBiomas no determina legalidad, responsabilidad ni restricciones
            relacionadas con las alertas. Estas evaluaciones corresponden a
            las autoridades y a las instituciones usuarias.</p>
            <p>La fecha de detección proviene del sistema proveedor y puede no
            coincidir con la fecha exacta del evento. Los datos recientes son
            parciales y están sujetos a actualización.</p>
        """,
    },
    "CO": {
        "version": "2026-07-30-1",
        "url": "https://colombia.alerta.mapbiomas.org/nota-informativa/",
        "html": """
            <h2>Nota informativa — Colombia</h2>
            <p>MapBiomas Alerta Colombia valida y refina alertas de
            deforestación y pérdida de vegetación natural en el país mediante
            imágenes satelitales de alta resolución espacio-temporal.</p>
            <p><b>Advertencia:</b> MapBiomas no define la legalidad,
            responsabilidad ni las restricciones relacionadas con las
            alertas. Estas evaluaciones corresponden a los usuarios,
            organismos públicos e instituciones privadas o financieras.</p>
            <p>La fecha de detección es la informada por el proveedor y no
            necesariamente representa el momento exacto del evento. Los datos
            actuales son parciales, están en actualización y pueden incluir
            vegetación no leñosa según la fuente de detección.</p>
            <p>Durante el refinamiento y la generalización del polígono puede
            existir variación en el área final.</p>
        """,
    },
    "PE": {
        "version": "2026-07-30-1",
        "url": "https://peru.alerta.mapbiomas.org/nota-informativa/",
        "html": """
            <h2>Nota informativa — Perú</h2>
            <p>MapBiomas Alerta Perú transforma alertas de deforestación de
            distintas fuentes en datos verificados y contextualizados,
            utilizando imágenes de alta resolución.</p>
            <p><b>Advertencia:</b> los datos publicados son objetivos y
            técnicos. MapBiomas no determina legalidad, responsabilidades ni
            restricciones asociadas a las alertas y no se responsabiliza por
            decisiones o acciones tomadas por terceros.</p>
            <p>La fecha de detección corresponde al proveedor y no indica
            necesariamente cuándo ocurrió la deforestación. Los datos del año
            en curso son parciales y pueden cambiar.</p>
            <p>Las categorías territoriales proceden de diversas instituciones
            y pueden estar sujetas a actualizaciones o estar incompletas.</p>
        """,
    },
    "ID": {
        "version": "2026-07-30-1",
        "html": """
            <h2>Informative notice — Indonesia</h2>
            <p>MapBiomas Alert Indonesia validates and refines deforestation
            and natural vegetation loss alerts using high-resolution
            satellite imagery.</p>
            <p><b>Important:</b> published alerts are technical information.
            MapBiomas does not determine legality, liability or restrictions
            related to an alert. Those assessments remain the responsibility
            of public authorities and data users.</p>
            <p>Detection dates originate from source systems and may not be
            the exact date of the event. Recent data are partial and may be
            updated as the initiative develops.</p>
        """,
    },
}
