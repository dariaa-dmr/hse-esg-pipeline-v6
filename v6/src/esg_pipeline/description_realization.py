"""Finite audited realizations: arbitrary added attributes fail closed."""
def realizations(f):
    m=f['metric']; v=f['value']
    templates={
        'company_name': ['Наименование компании — «{v}».', 'Компания называется «{v}».'],
        'sector': ['Компания относится к сектору «{v}».'],
        'industry': ['Компания работает в сфере «{v}».'],
        'subindustry': ['Подотрасль компании — «{v}».'],
        'registration_region': ['Регион регистрации компании — «{v}».'],
        'operation_region': ['Подтверждённый регион деятельности компании — «{v}».'],
        'operation_location': ['Подтверждённое место деятельности компании — «{v}».'],
    }
    if m=='headquarters':
        label='Местонахождение' if f['precision']=='LOCATION' else 'Регион'
        return [f'{label} штаб-квартиры компании — «{v}».']
    if m in templates:return [t.format(v=v) for t in templates[m]]
    if m=='revenue' and f['unit']=='RUB':
        return [f"Выручка за {f['reference_period']} год составила {v} рублей."]
    if m=='employees':
        # Never turn a point-in-time headcount into an annual average.
        label='Средняя численность' if 'AVERAGE' in f['measurement_semantics'].upper() else 'Численность'
        return [f"{label} за {f['reference_period']} год составила {v} человек."]
    return []
