import sys
import os
from uuid import uuid4

from nicegui import ui, app
from ui_theme import PAGE_STYLE
from ui_helpers import find_record, get_full_name
from constants import TOUR_WEEKS, MAX_UPLOAD_BYTES

from analytics import COLUMNS, OPERATORS, Criterion, parse_text_query, search_sales
from data_io import (
    export_countries_csv, export_json, export_sales_csv, import_countries_csv,
    import_json, parse_date, select_sales,
)
from database import DATABASE_PATH, Database, from_cents, quote_price as calc_price, to_cents

repository = Database(os.environ.get('NAVIIIGO_DB', str(DATABASE_PATH)))
db = {}
database_revision = uuid4().hex


def refresh_data():
    db.update(repository.load())


def get_country(cid): return find_record(db, 'countries', cid, {'name': 'Неизвестно'})
def get_hotel(hid): return find_record(db, 'hotels', hid, {'name': 'Неизвестно', 'stars': 0, 'country_id': 0, 'climate': ''})
def get_tour(tid): return find_record(db, 'tours', tid)
def get_client(cid): return find_record(db, 'clients', cid)
def get_employee(eid): return find_record(db, 'employees', eid)

@ui.page('/')
def main_page():
    refresh_data()
    page_revision = database_revision
    session = app.storage.user
    if session.get('database_revision') != database_revision:
        session.update(user_role=None, user_id=None, cart=[], staff_cart=[],
                       database_revision=database_revision, staff_client=None)

    def sync_database_revision():
        if page_revision != database_revision:
            ui.navigate.to('/')

    ui.timer(0.5, sync_database_revision)
    ui.add_head_html(PAGE_STYLE)

    if 'user_role' not in app.storage.user: app.storage.user['user_role'] = None
    if 'user_id' not in app.storage.user: app.storage.user['user_id'] = None
    if 'cart' not in app.storage.user: app.storage.user['cart'] = []
    if 'staff_cart' not in app.storage.user: app.storage.user['staff_cart'] = []

    # === ДИАЛОГ НАСТРОЕК ===
    with ui.dialog() as settings_dialog, ui.card().classes('nav-card w-80 p-4'):
        ui.label('Настройки интерфейса').classes('text-xl font-bold mb-4 text-center w-full text-pink-600')
        
        ui.label('Тема оформления:').classes('font-bold mt-2')
        ui.toggle(['Светлая', 'Темная'], value='Светлая').classes('w-full mb-4')
        
        ui.label('Шрифт:').classes('font-bold')
        ui.select(['Segoe UI', 'Arial', 'Times New Roman', 'Courier New'], value='Segoe UI').classes('w-full mb-4')
        
        ui.button('Закрыть', on_click=settings_dialog.close).classes('w-full bg-pink-300 text-black font-bold')

    # === ШАПКА САЙТА ===
    with ui.header().classes('bg-pink-100 items-center justify-between p-4'):
        ui.html('<div class="main-title" style="font-size:1.5rem;">Navii<span style="color:#2E8B57">go</span> ✈️</div>')
        
        with ui.row().classes('items-center gap-4'):
            # Кнопка Настройки (Заглушка)
            ui.button('⚙️ Настройки', on_click=lambda: settings_dialog.open()).props('flat color=black')
            
            # Контейнер для кнопок Войти/Выйти
            auth_container = ui.row().classes('items-center gap-4')

    main_container = ui.column().classes('w-full max-w-6xl mx-auto p-4 gap-6')
    def current_account():
        role, user_id = session.get('user_role'), session.get('user_id')
        if role == 'client':
            return get_client(user_id)
        if role in ('staff', 'admin'):
            employee = get_employee(user_id)
            if employee and employee['role'] == role:
                return employee
        return None

    if session.get('user_role') and not current_account():
        session.update(user_role=None, user_id=None, cart=[], staff_cart=[], staff_client=None)

    def can_use(*roles):
        return (page_revision == database_revision and session['user_role'] in roles
                and current_account() is not None)

    def change(operation, roles=('staff', 'admin')):
        if not can_use(*roles):
            ui.notify('Войдите с подходящей ролью.', type='warning')
            return
        try:
            operation()
        except ValueError as error:
            ui.notify(str(error), type='negative')
            return
        render_content()

    def create_record(table, **fields):
        roles = ('staff', 'admin') if table == 'clients' else ('admin',)
        change(lambda: repository.add(table, **fields), roles)

    def delete_record(table, record_id):
        roles = ('staff', 'admin') if table == 'clients' else ('admin',)
        change(lambda: repository.remove(table, record_id), roles)

    def render_auth():
        auth_container.clear()
        with auth_container:
            role = app.storage.user['user_role']
            if not role:
                with ui.dialog() as dialog_login, ui.card().classes('nav-card w-96'):
                    ui.label('Вход').classes('text-xl font-bold text-green-700 mb-4')
                    login_in = ui.input('Логин').classes('w-full')
                    pwd_in = ui.input('Пароль', password=True, password_toggle_button=True).classes('w-full')
                    def do_login():
                        refresh_data()
                        emp = next((e for e in db["employees"] if e["login"] == login_in.value.strip() and e["password"] == pwd_in.value), None)
                        if emp:
                            app.storage.user.update({'user_role': emp["role"], 'user_id': emp["id"]})
                            ui.notify(f'Добро пожаловать, {emp["fio"]}!', type='positive')
                            dialog_login.close(); render_auth(); render_content()
                            return
                        cli = next((c for c in db["clients"] if c["login"] == login_in.value.strip() and c["password"] == pwd_in.value), None)
                        if cli:
                            app.storage.user.update({'user_role': 'client', 'user_id': cli["id"]})
                            ui.notify(f'Добро пожаловать, {cli["name"]}!', type='positive')
                            dialog_login.close(); render_auth(); render_content()
                            return
                        ui.notify('Неверный логин или пароль', type='negative')
                    ui.button('Войти', on_click=do_login).classes('w-full mt-4')
                    ui.label('Демо: admin, staff, client. Пароли выводятся при инициализации базы.').classes('text-xs text-gray-500 mt-2 text-center')
                
                with ui.dialog() as dialog_reg, ui.card().classes('nav-card w-96'):
                    ui.label('Регистрация клиента').classes('text-xl font-bold text-pink-600 mb-4')
                    reg_login = ui.input('Логин').classes('w-full'); reg_pwd = ui.input('Пароль', password=True).classes('w-full')
                    reg_surname = ui.input('Фамилия').classes('w-full'); reg_name = ui.input('Имя').classes('w-full')
                    reg_patronymic = ui.input('Отчество').classes('w-full'); reg_phone = ui.input('Телефон').classes('w-full')
                    reg_address = ui.input('Адрес').classes('w-full')
                    def do_register():
                        if not all(value.strip() for value in (reg_login.value, reg_pwd.value,
                                                                 reg_surname.value, reg_name.value, reg_phone.value)):
                            ui.notify('Заполните фамилию, имя, телефон, логин и пароль.', type='warning')
                            return
                        try:
                            client_id = repository.add(
                                'clients', login=reg_login.value, password=reg_pwd.value,
                                surname=reg_surname.value.strip(), name=reg_name.value.strip(),
                                patronymic=reg_patronymic.value.strip(), phone=reg_phone.value.strip(),
                                address=reg_address.value.strip(),
                            )
                        except ValueError as error:
                            ui.notify(str(error), type='negative')
                            return
                        refresh_data()
                        session.update(user_role='client', user_id=client_id)
                        ui.notify('Регистрация успешна!', type='positive')
                        dialog_reg.close(); render_auth(); render_content()
                    ui.button('Зарегистрироваться', on_click=do_register).classes('w-full mt-4 bg-pink-400 text-white')

                ui.button('Войти', on_click=dialog_login.open).classes('mr-2')
                ui.button('Регистрация', on_click=dialog_reg.open).props('outline color=pink')
            else:
                name = get_full_name(get_client(app.storage.user['user_id'])) if role == 'client' else get_employee(app.storage.user['user_id'])['fio']
                ui.label(f'Вы: {name} ({role})').classes('text-green-700 font-bold')
                def logout():
                    app.storage.user.update({'user_role': None, 'user_id': None, 'cart': [], 'staff_cart': [], 'staff_client': None})
                    render_auth(); render_content()
                ui.button('Выйти', on_click=logout).props('flat color=pink')

    def render_content():
        refresh_data()
        main_container.clear()
        role = app.storage.user['user_role']
        with main_container:
            if not role or role == 'client': render_client_view()
            elif role == 'staff': render_staff_view()
            elif role == 'admin': render_staff_view(); render_admin_view()

    # ================= КЛИЕНТ =================
    def render_client_view():
        with ui.element('div').classes('welcome-banner w-full'):
            ui.html('<div class="welcome-title">Вас приветствует компания Naviiigo!</div>')
            ui.html('<div class="welcome-subtitle">Предлагаем вам выбрать страну и категорию отеля</div>')
            ui.label('🔥 Горячие акции и скидки:').classes('text-lg font-bold text-pink-500 mt-4 mb-2')
            with ui.row().classes('w-full justify-center gap-4 flex-wrap'):
                for d in db["discounts"]:
                    with ui.element('div').classes('promo-card w-64'):
                        ui.label(d["name"]).classes('font-bold text-green-700')
                        ui.label(f'Скидка: {d["amount"]} ₽').classes('text-pink-500')

        with ui.tabs().classes('w-full text-pink-600') as client_tabs:
            tab_catalog = ui.tab('Каталог туров'); tab_cart = ui.tab('Корзина'); tab_my_tickets = ui.tab('Мои путевки')
        with ui.tab_panels(client_tabs, value=tab_catalog).classes('w-full bg-transparent'):
            with ui.tab_panel(tab_catalog):
                with ui.row().classes('w-full gap-4 items-end bg-white p-4 rounded shadow-sm border border-pink-200 mb-4'):
                    country_filter = ui.select({0: 'Все', **{c['id']: c['name'] for c in db['countries']}}, value=0, label='Страна').classes('w-32')
                    stars_filter = ui.select({0: 'Все', **{n: str(n) for n in range(1, 6)}}, value=0, label='Категория').classes('w-28')
                    weeks_filter = ui.select(list(TOUR_WEEKS), value=1, label='Недель').classes('w-24')
                    max_price = ui.number('Макс. цена, ₽', value=None).classes('w-32')
                    def filter_tours():
                        tours_grid.clear()
                        with tours_grid:
                            for t in db["tours"]:
                                h = get_hotel(t["hotel_id"]); c_name = get_country(h["country_id"])["name"]
                                if country_filter.value and h['country_id'] != country_filter.value: continue
                                if stars_filter.value and h['stars'] != stars_filter.value: continue
                                if max_price.value is not None and calc_price(t["base_price"], weeks_filter.value) > max_price.value: continue
                                
                                with ui.card().classes('nav-card p-4 w-72'):
                                    ui.label(f'{c_name}: {h["name"]} {"⭐"*h["stars"]}').classes('text-lg font-bold text-green-700')
                                    ui.label(f'Климат: {h["climate"]}').classes('text-sm text-gray-600')
                                    ui.label(f'1 нед: {calc_price(t["base_price"], 1)} ₽ | 2 нед: {calc_price(t["base_price"], 2)} ₽ | 4 нед: {calc_price(t["base_price"], 4)} ₽').classes('text-xs font-bold text-pink-500 my-2')
                                    
                                    with ui.row().classes('items-center gap-2'):
                                        default_week = weeks_filter.value
                                        dur = ui.select(list(TOUR_WEEKS), value=default_week, label='Недель').classes('w-20')
                                        ui.button('В корзину', on_click=lambda tid=t["id"], d=dur: add_to_cart(tid, d.value)).classes('flex-grow text-sm')
                    ui.button('Фильтр', on_click=filter_tours)
                tours_grid = ui.row().classes('w-full gap-4 flex-wrap')
                filter_tours()

            with ui.tab_panel(tab_cart):
                cart_container = ui.column().classes('w-full')
                def render_cart():
                    cart_container.clear()
                    with cart_container:
                        cart = app.storage.user['cart']
                        if not cart: ui.label('Корзина пуста.').classes('text-gray-500 text-center w-full mt-10'); return
                        total_cents = 0
                        for item in cart:
                            t = get_tour(item['tour_id'])
                            if not t:
                                ui.button('Удалить недоступный тур', on_click=lambda i=item: remove_from_cart(i))
                                continue
                            h = get_hotel(t['hotel_id'])
                            price = calc_price(t['base_price'], item['weeks'])
                            total_cents += to_cents(price)
                            with ui.row().classes('w-full bg-white p-2 rounded border border-green-200 justify-between items-center'):
                                ui.label(f'{h["name"]} - {item["weeks"]} нед. = {price} ₽')
                                ui.button(icon='delete', on_click=lambda i=item: remove_from_cart(i)).props('flat color=red')
                        ui.label(f'Итого: {from_cents(total_cents)} ₽').classes('text-xl font-bold text-right text-green-700 w-full mt-2')
                        
                        with ui.card().classes('nav-card w-full mt-4 p-4'):
                            ui.label('Оформление (Проверьте данные)').classes('text-lg font-bold text-pink-500 mb-2')
                            u = get_client(app.storage.user['user_id']) if app.storage.user['user_role'] == 'client' else None
                            if u:
                                ui.label(f'{get_full_name(u)} · {u["phone"]}')
                                ui.label(u['address'])
                            dep_date = ui.input('Дата отправления (ГГГГ-ММ-ДД)').classes('w-full')
                            
                            def checkout():
                                if not can_use('client'):
                                    ui.notify('Войдите как клиент.', type='warning')
                                    return
                                if not (u and u['name'].strip() and u['phone'].strip()):
                                    ui.notify('Для заказа заполните имя и телефон в карточке клиента.', type='warning')
                                    return
                                try:
                                    repository.create_sale(session['user_id'], cart, dep_date.value)
                                except ValueError as error:
                                    ui.notify(str(error), type='negative')
                                    return
                                ui.notify('Успешно оформлено!', type='positive')
                                cart.clear(); render_content()
                            ui.button('Оформить', on_click=checkout).classes('w-full mt-4')
                render_cart()

            with ui.tab_panel(tab_my_tickets):
                for sale in reversed([s for s in db["sales"] if s["client_id"] == app.storage.user['user_id']]):
                    is_cancelled = sale["status"] == "cancelled"
                    with ui.card().classes(f'w-full mb-4 p-4 {"bg-gray-100" if is_cancelled else "bg-white"}'):
                        with ui.row().classes('w-full justify-between'):
                            ui.label(f'Заказ #{sale["id"]} от {sale["date"]}').classes('text-lg font-bold text-green-700')
                            ui.badge('ОТМЕНЕНО' if is_cancelled else 'АКТИВНО', color='grey' if is_cancelled else 'green')
                        ui.label(f'Дата вылета: {sale["dep_date"]}').classes('text-md text-pink-500 font-bold my-2')
                        for item in [i for i in db["sale_items"] if i["sale_id"] == sale["id"]]:
                            t = get_tour(item['tour_id']); h = get_hotel(t['hotel_id']); c = get_country(h['country_id'])
                            ui.label(f'🌍 {c["name"]} | {h["name"]} | {item["weeks"]} нед. | {item["price"]} ₽').classes('text-sm text-gray-700 ml-4')
                        ui.label(f'Итого: {sale["total"]} ₽').classes('text-xl font-bold text-green-700 mt-2')
                        if not is_cancelled:
                            ui.button('Отменить', on_click=lambda s=sale: change(lambda: repository.cancel_sale(s['id'], session['user_id']), ('client',))).props('flat color=red icon=cancel')

    def add_to_cart(tour_id, weeks):
        if not can_use('client'): ui.notify('Войдите как клиент.', type='warning'); return
        app.storage.user['cart'].append({"tour_id": tour_id, "weeks": weeks}); ui.notify('В корзине!'); render_content()
    def remove_from_cart(item): app.storage.user['cart'].remove(item); render_content()

    # ================= СОТРУДНИК =================
    def render_staff_view():
        client_options = {c['id']: f'{get_full_name(c)} (Тел: {c["phone"]})' for c in db['clients']}
        selected_client = session.get('staff_client')
        if selected_client not in client_options:
            selected_client = None
        ui.label('Панель сотрудника').classes('text-2xl main-title bg-yellow-100 p-2 rounded mt-8')
        with ui.tabs().classes('w-full') as tabs:
            t_sale = ui.tab('Оформить продажу'); t_history = ui.tab('История продаж'); t_clients = ui.tab('База клиентов'); t_analytics = ui.tab('Аналитический поиск')
        with ui.tab_panels(tabs, value=t_sale).classes('w-full bg-transparent'):
            
            # ОФОРМЛЕНИЕ ПРОДАЖИ (С КОРЗИНОЙ)
            with ui.tab_panel(t_sale):
                with ui.element('div').classes('w-full grid grid-cols-1 md:grid-cols-2 gap-4 items-start'):
                    # Левая часть: Добавление туров
                    with ui.card().classes('nav-card w-full p-4'):
                        ui.label('1. Добавить тур в сделку').classes('text-lg font-bold text-green-700 mb-2')
                        client_select = ui.select(client_options, label='Клиент', with_input=True,
                                                  value=selected_client,
                                                  on_change=lambda event: session.update(staff_client=event.value)).classes('w-full mb-2')
                        tour_select = ui.select({t["id"]: f'{get_hotel(t["hotel_id"])["name"]} ({t["base_price"]}₽/нед)' for t in db["tours"]}, label='Тур').classes('w-full mb-2')
                        weeks_select = ui.select(list(TOUR_WEEKS), value=1, label='Недель').classes('w-full mb-2')
                        
                        def add_to_staff_cart():
                            if not (can_use('staff', 'admin') and tour_select.value):
                                ui.notify('Выберите тур.', type='warning')
                                return
                            app.storage.user['staff_cart'].append({"tour_id": tour_select.value, "weeks": weeks_select.value})
                            render_content()
                        ui.button('Добавить в сделку', on_click=add_to_staff_cart).classes('w-full')
                    
                    # Правая часть: Оформление
                    with ui.card().classes('nav-card w-full p-4'):
                        ui.label('2. Завершить сделку').classes('text-lg font-bold text-green-700 mb-2')
                        staff_cart = app.storage.user['staff_cart']
                        if not staff_cart: ui.label('В сделке пока нет туров').classes('text-gray-500 my-2')
                        for i, item in enumerate(staff_cart):
                            t = get_tour(item['tour_id'])
                            if not t:
                                ui.button('Удалить недоступный тур',
                                          on_click=lambda idx=i: [staff_cart.pop(idx), render_content()])
                                continue
                            price = calc_price(t['base_price'], item['weeks'])
                            with ui.row().classes('w-full justify-between items-center border-b py-1'):
                                ui.label(f'{get_hotel(t["hotel_id"])["name"]} - {item["weeks"]} н. = {price} ₽')
                                ui.button(icon='close', on_click=lambda idx=i: [app.storage.user['staff_cart'].pop(idx), render_content()]).props('flat color=red size=sm')
                        
                        dep_date_input = ui.input('Дата отправления (ГГГГ-ММ-ДД)').classes('w-full mt-2')
                        discount_select = ui.select({d["id"]: f'{d["name"]} (-{d["amount"]} ₽)' for d in db["discounts"]}, multiple=True, label='Скидки').classes('w-full')
                        
                        def process_staff_sale():
                            if not can_use('staff', 'admin'):
                                return
                            if not client_select.value:
                                ui.notify('Выберите клиента.', type='warning')
                                return
                            try:
                                sale_id, final_price = repository.create_sale(
                                    client_select.value, staff_cart, dep_date_input.value,
                                    employee_id=session['user_id'], discount_ids=discount_select.value or (),
                                )
                            except ValueError as error:
                                ui.notify(str(error), type='negative')
                                return
                            ui.notify(f'Сделка #{sale_id} оформлена! Итог: {final_price} ₽', type='positive')
                            app.storage.user['staff_cart'].clear(); render_content()
                        ui.button('Сохранить сделку', on_click=process_staff_sale).classes('w-full mt-4 bg-green-400 text-white')

            # ИСТОРИЯ ПРОДАЖ С ФИЛЬТРАМИ
            with ui.tab_panel(t_history):
                with ui.row().classes('w-full gap-2 mb-4 bg-white p-2 rounded'):
                    date_filter = ui.input('Дата (ГГГГ-ММ-ДД)').classes('w-40')
                    client_filter = ui.select({0: 'Все клиенты', **{c["id"]: get_full_name(c) for c in db["clients"]}}, value=0, label='Клиент').classes('w-64')
                    def apply_history_filter():
                        if date_filter.value:
                            try:
                                parse_date(date_filter.value)
                            except ValueError as error:
                                ui.notify(str(error), type='negative')
                                return
                        refresh_data()
                        history_grid.clear()
                        with history_grid:
                            for s in reversed(db["sales"]):
                                if date_filter.value and s["date"] != date_filter.value: continue
                                if client_filter.value != 0 and s["client_id"] != client_filter.value: continue
                                cli = get_client(s["client_id"]); emp = get_employee(s["employee_id"])
                                ui.label(f'#{s["id"]} | {s["date"]} | {get_full_name(cli)} | {s["total"]} ₽ | {s["status"]} | Менеджер: {emp["fio"] if emp else "Онлайн"}').classes('w-full bg-white p-2 border-b text-sm')
                    ui.button('Искать', on_click=apply_history_filter).classes('mt-4')
                history_grid = ui.column().classes('w-full')
                apply_history_filter()

            # БАЗА КЛИЕНТОВ (РЕДАКТИРОВАНИЕ)
            with ui.tab_panel(t_clients):
                with ui.row().classes('w-full gap-4'):
                    with ui.card().classes('nav-card w-1/3 p-4'):
                        ui.label('Новый клиент').classes('text-lg font-bold mb-2')
                        r_sur = ui.input('Фамилия').classes('w-full')
                        r_name = ui.input('Имя').classes('w-full')
                        r_pat = ui.input('Отчество').classes('w-full')
                        r_phone = ui.input('Телефон').classes('w-full')
                        r_address = ui.input('Адрес').classes('w-full')
                        r_log = ui.input('Логин').classes('w-full')
                        r_password = ui.input('Пароль', password=True).classes('w-full')

                        def create_client():
                            if not all(field.value.strip() for field in (r_sur, r_name, r_phone, r_log, r_password)):
                                ui.notify('Заполните фамилию, имя, телефон, логин и пароль.', type='warning')
                                return
                            create_record('clients', surname=r_sur.value.strip(), name=r_name.value.strip(),
                                          patronymic=r_pat.value.strip(), phone=r_phone.value.strip(),
                                          address=r_address.value.strip(), login=r_log.value, password=r_password.value)

                        ui.button('Создать', on_click=create_client).classes('w-full mt-2')

                    with ui.card().classes('nav-card w-2/3 p-4'):
                        ui.label('Существующие клиенты').classes('text-lg font-bold mb-2')
                        for client in db["clients"]:
                            with ui.row().classes('w-full items-center gap-2 border-b py-1'):
                                surname = ui.input('Фамилия', value=client['surname']).classes('w-1/4')
                                name = ui.input('Имя', value=client['name']).classes('w-1/4')
                                phone = ui.input('Телефон', value=client['phone']).classes('w-1/4')
                                ui.button(icon='save', on_click=lambda cid=client['id'], a=surname, b=name, c=phone:
                                          change(lambda: repository.edit_client(cid, a.value, b.value, c.value)))
                                ui.button(icon='delete', on_click=lambda cid=client['id']:
                                          delete_record('clients', cid)).props('flat color=red size=sm')

            with ui.tab_panel(t_analytics):
                render_analytics_view()

    def render_analytics_view():
        with ui.card().classes('nav-card w-full'):
            ui.label('Критерии поиска продаж').classes('text-lg font-bold')
            with ui.row().classes('w-full items-end'):
                mode = ui.select({'all': 'Все условия (И)', 'any': 'Любое условие (ИЛИ)'},
                                 value='all', label='Совпадение').classes('w-56')
                ui.button('Добавить условие', on_click=lambda: add_condition())
                ui.button('Найти продажи', on_click=lambda: run_search())
            condition_panel = ui.column().classes('w-full gap-1')
            controls = []
            with ui.row().classes('w-full items-end'):
                phrase = ui.input('Запрос текстом',
                                  placeholder='страна Турция; 5 звёзд; до 100000; активна').classes('flex-1')
                ui.button('Разобрать запрос', on_click=lambda: apply_text())

        results = ui.column().classes('w-full')

        def add_condition(initial=None):
            field_name = initial.field if initial else 'Страна'
            initial_ops = list(OPERATORS[COLUMNS[field_name][1]])
            with condition_panel, ui.row().classes('w-full items-center gap-3') as row:
                field = ui.select(list(COLUMNS), value=field_name, label='Критерий').classes('w-64')
                op = ui.select(initial_ops, value=initial.operator if initial else initial_ops[0],
                               label='Сравнение').classes('w-32')
                value = ui.input('Значение', value=initial.value if initial else '').classes('flex-1')
                entry = (field, op, value)
                controls.append(entry)

                def change_field(event):
                    options = list(OPERATORS[COLUMNS[event.value][1]])
                    op.set_options(options, value=options[0])

                def remove_condition():
                    controls.remove(entry)
                    row.delete()

                field.on_value_change(change_field)
                ui.button(icon='close', on_click=remove_condition).props('flat').tooltip('Удалить условие')

        def apply_text():
            try:
                criteria = parse_text_query(phrase.value)
            except ValueError as error:
                ui.notify(str(error), type='warning')
                return
            condition_panel.clear()
            controls.clear()
            mode.value = 'all'
            for rule in criteria:
                add_condition(rule)

        def run_search():
            if not can_use('staff', 'admin'):
                return
            criteria = [Criterion(field.value, op.value, value.value)
                        for field, op, value in controls if value.value.strip()]
            try:
                rows, totals = search_sales(repository, criteria, mode=mode.value)
            except ValueError as error:
                ui.notify(str(error), type='negative')
                return
            results.clear()
            with results:
                ui.label(f'Сделок: {totals["deals"]}   ·   Путёвок по условиям: {totals["tickets"]}').classes('text-lg font-bold')
                ui.label(f'Сумма сделок: {totals["total"]} ₽   ·   Скидки: {totals["discounts"]} ₽')
                if not rows:
                    ui.label('Продажи по заданным условиям не найдены.')
                    return
                if totals['deals'] > len(rows):
                    ui.label(f'Показано первых {len(rows)} сделок.')
                headers = {
                    'id': '№', 'date': 'Оформление', 'dep_date': 'Отправление',
                    'destinations': 'Страны', 'tickets': 'Путёвок', 'total': 'Итог, ₽',
                    'discount_total': 'Скидка, ₽', 'status': 'Статус',
                }
                columns = [{'name': key, 'field': key, 'label': label, 'align': 'left'}
                           for key, label in headers.items()]
                ui.table(columns=columns, rows=rows, row_key='id').classes('w-full')

        add_condition()

    # ================= АДМИН =================
    def render_admin_view():
        ui.label('Панель администратора').classes('text-2xl main-title bg-red-100 p-2 rounded mt-8')
        with ui.tabs().classes('w-full') as tabs:
            t_countries = ui.tab('Страны'); t_hotels = ui.tab('Отели'); t_tours = ui.tab('Туры'); t_discounts = ui.tab('Скидки'); t_employees = ui.tab('Сотрудники'); t_reports = ui.tab('Отчеты'); t_exchange = ui.tab('Обмен данными')
        with ui.tab_panels(tabs, value=t_countries).classes('w-full bg-transparent'):
            with ui.tab_panel(t_countries):
                for c in db["countries"]:
                    with ui.row().classes('w-full justify-between border-b p-1'):
                        ui.label(c["name"]); ui.button(icon='delete', on_click=lambda cid=c["id"]: delete_record('countries', cid)).props('flat color=red size=sm')
                with ui.row().classes('mt-2'):
                    new_c = ui.input('Название страны').classes('flex-grow')

                    def add_country():
                        name = new_c.value.strip()
                        if not name or '\n' in name or '\r' in name:
                            ui.notify('Заполните название страны в одну строку.', type='negative')
                            return
                        create_record('countries', name=name)

                    ui.button('Добавить', on_click=add_country)
            with ui.tab_panel(t_hotels):
                for h in db["hotels"]:
                    with ui.row().classes('w-full justify-between border-b p-1 items-center'):
                        ui.label(f'{h["name"]} ({h["stars"]}⭐) - {get_country(h["country_id"])["name"]}'); ui.button(icon='delete', on_click=lambda hid=h["id"]: delete_record('hotels', hid)).props('flat color=red size=sm')
                with ui.row().classes('mt-2'):
                    new_h_name = ui.input('Название').classes('flex-grow')
                    new_h_stars = ui.number('Звёзды', value=3, min=1, max=5, step=1).classes('w-20')
                    new_h_country = ui.select({c["id"]: c["name"] for c in db["countries"]}, label='Страна').classes('w-40')
                    new_h_address = ui.input('Адрес')
                    new_h_climate = ui.input('Климат')

                    def create_hotel():
                        stars = new_h_stars.value
                        if stars not in range(1, 6) or not new_h_country.value:
                            ui.notify('Выберите страну и укажите категорию от 1 до 5.', type='warning')
                            return
                        create_record('hotels', country_id=new_h_country.value, name=new_h_name.value.strip(),
                                      stars=int(stars), address=new_h_address.value.strip(),
                                      climate=new_h_climate.value.strip())

                    ui.button('Добавить', on_click=create_hotel)
            with ui.tab_panel(t_tours):
                for t in db["tours"]:
                    h = get_hotel(t["hotel_id"])
                    with ui.row().classes('w-full justify-between border-b p-1 items-center'):
                        ui.label(f'{h["name"]} - База: {t["base_price"]} ₽'); ui.button(icon='delete', on_click=lambda tid=t["id"]: delete_record('tours', tid)).props('flat color=red size=sm')
                with ui.row().classes('mt-2'):
                    new_t_hotel = ui.select({h["id"]: f'{h["name"]}' for h in db["hotels"]}, label='Отель').classes('flex-grow'); new_t_price = ui.number('База (₽/нед)').classes('w-32')
                    ui.button('Добавить', on_click=lambda: create_record('tours', hotel_id=new_t_hotel.value, base_price=new_t_price.value))
            with ui.tab_panel(t_discounts):
                for d in db["discounts"]:
                    with ui.row().classes('w-full justify-between border-b p-1 items-center'):
                        ui.label(f'{d["name"]} ({d["amount"]} ₽) Сумм: {d["is_stackable"]}'); ui.button(icon='delete', on_click=lambda did=d["id"]: delete_record('discounts', did)).props('flat color=red size=sm')
                with ui.row().classes('mt-2'):
                    new_d_name = ui.input('Название').classes('flex-grow'); new_d_amt = ui.number('Сумма').classes('w-24'); new_d_stack = ui.checkbox('Суммируемая')
                    ui.button('Добавить', on_click=lambda: create_record('discounts', name=new_d_name.value, amount=new_d_amt.value, is_stackable=new_d_stack.value))
            with ui.tab_panel(t_employees):
                for e in db["employees"]:
                    if e["role"] != "admin": 
                        with ui.row().classes('w-full justify-between border-b p-1'):
                            ui.label(f'{e["fio"]} (Логин: {e["login"]})'); ui.button(icon='delete', on_click=lambda eid=e["id"]: delete_record('employees', eid)).props('flat color=red size=sm')
                with ui.row().classes('mt-2'):
                    new_e_fio = ui.input('ФИО').classes('flex-grow'); new_e_log = ui.input('Логин').classes('w-32'); new_e_pwd = ui.input('Пароль', password=True).classes('w-32')
                    ui.button('Добавить', on_click=lambda: create_record('employees', fio=new_e_fio.value, login=new_e_log.value, password=new_e_pwd.value, role="staff"))
            
            # ОТЧЕТЫ С ФИЛЬТРОМ ПО ДАТЕ
            with ui.tab_panel(t_reports):
                with ui.row().classes('w-full gap-2 items-end mb-4 bg-white p-2 rounded'):
                    start_date = ui.input('С даты (ГГГГ-ММ-ДД)').classes('w-40')
                    end_date = ui.input('По дату (ГГГГ-ММ-ДД)').classes('w-40')
                    
                report_container = ui.column().classes('w-full')
                def generate_report():
                    try:
                        filtered_sales = select_sales(repository.load()['sales'], start_date.value, end_date.value)
                    except ValueError as error:
                        ui.notify(str(error), type='negative')
                        return
                    report_container.clear()
                    with report_container:
                        total_sales = sum(s["total"] for s in filtered_sales)
                        total_discounts = sum(s["discount_total"] for s in filtered_sales)
                        
                        ui.label(f'💰 Сумма продаж за период: {total_sales} ₽').classes('text-xl text-green-700 mb-2')
                        ui.label(f'📉 Сумма скидок: {total_discounts} ₽').classes('text-xl text-pink-500 mb-4')
                        
                        ui.label('🏆 Популярные направления:').classes('text-md font-bold mb-2')
                        pop_count = {}
                        for s in filtered_sales:
                            for item in [i for i in db["sale_items"] if i["sale_id"] == s["id"]]:
                                t = get_tour(item["tour_id"])
                                if t:
                                    c_name = get_country(get_hotel(t["hotel_id"])["country_id"])["name"]
                                    pop_count[c_name] = pop_count.get(c_name, 0) + 1
                        for country, count in sorted(pop_count.items(), key=lambda x: x[1], reverse=True):
                            ui.label(f'  - {country}: {count} продаж').classes('text-gray-700')
                def download_sales():
                    try:
                        content = export_sales_csv(repository.load()['sales'], start_date.value, end_date.value)
                    except ValueError as error:
                        ui.notify(str(error), type='negative')
                        return
                    ui.download(content, 'sales.csv')

                with ui.row():
                    ui.button('Сформировать отчет', on_click=generate_report)
                    ui.button('Экспорт продаж в CSV', on_click=download_sales)
                generate_report()

            with ui.tab_panel(t_exchange):
                render_exchange_view()

    def render_exchange_view():
        def admin_allowed():
            return can_use('admin')

        def download_json():
            if admin_allowed():
                try:
                    content = export_json(repository.load())
                except (TypeError, ValueError):
                    ui.notify('Данные не удалось сохранить в JSON.', type='negative')
                    return
                ui.download(content, 'backup.json')

        def download_countries():
            if admin_allowed():
                ui.download(export_countries_csv(repository.load()['countries']), 'countries.csv')

        pending = None

        def apply_snapshot():
            global database_revision
            if not admin_allowed() or pending is None:
                return
            try:
                repository.replace(pending)
            except ValueError as error:
                ui.notify(str(error), type='negative')
                return
            refresh_data()
            database_revision = uuid4().hex
            app.storage.user.update(user_role=None, user_id=None, cart=[], staff_cart=[],
                                    database_revision=database_revision,
                                    restore_notice=True, staff_client=None)
            ui.navigate.to('/')

        with ui.dialog() as confirm, ui.card():
            ui.label('Восстановление заменит текущие данные и завершит сеанс.')
            ui.label('Для входа потребуются учётные данные из копии.')
            with ui.row():
                ui.button('Восстановить', on_click=apply_snapshot)
                ui.button('Отмена', on_click=confirm.close)

        async def upload_snapshot(event):
            nonlocal pending
            try:
                content = await event.file.read()
                if not admin_allowed():
                    return
                pending = import_json(content)
                confirm.open()
            except ValueError as error:
                pending = None
                ui.notify(str(error), type='negative')
            finally:
                snapshot_upload.reset()

        async def upload_countries(event):
            try:
                content = await event.file.read()
                if not admin_allowed():
                    return
                count, fixes = repository.merge_countries(content, import_countries_csv)
                ui.notify(f'Обработано строк: {count}. Удалены пробелы в строках: {fixes}.',
                          type='positive')
                render_content()
            except ValueError as error:
                ui.notify(str(error), type='negative')
                countries_upload.reset()

        def reject_upload():
            ui.notify('Проверьте расширение и размер файла (до 10 МБ).', type='negative')

        with ui.row().classes('items-start gap-6'):
            with ui.card().classes('nav-card'):
                ui.label('Резервная копия JSON').classes('text-lg font-bold')
                ui.label('Копия содержит данные для входа.')
                ui.button('Экспорт JSON', on_click=download_json)
                snapshot_upload = ui.upload(label='Импорт JSON', on_upload=upload_snapshot,
                                            auto_upload=True, max_file_size=MAX_UPLOAD_BYTES,
                                            on_rejected=reject_upload).props('accept=.json')
            with ui.card().classes('nav-card'):
                ui.label('Справочник стран CSV').classes('text-lg font-bold')
                ui.button('Экспорт стран в CSV', on_click=download_countries)
                countries_upload = ui.upload(label='Импорт стран из CSV', on_upload=upload_countries,
                                             auto_upload=True, max_file_size=MAX_UPLOAD_BYTES,
                                             on_rejected=reject_upload).props('accept=.csv')

    render_auth()
    render_content()
    if session.pop('restore_notice', False):
        ui.notify('Копия восстановлена. Войдите в систему.', type='positive')

if __name__ in {"__main__", "__mp_main__"}:
    try:
        refresh_data()
    except ValueError as error:
        raise SystemExit(str(error)) from error
    ui.run(native='--native' in sys.argv, host='127.0.0.1', port=8080,
           window_size=(1200, 950) if '--native' in sys.argv else None,
           title='Naviiigo — Туристическая фирма', reload=False,
           favicon='✈️', storage_secret=database_revision)