import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from io import BytesIO
import re

# ------------------- Настройка страницы -------------------
st.set_page_config(
    page_title="Анализ инфляции и зарплат",
    page_icon="💰",
    layout="wide"
)

st.title("📊 Анализ инфляции и заработных плат в России")
st.markdown("""
Загрузите два Excel-файла:
- **Зарплаты** (среднемесячная номинальная заработная плата по видам деятельности)
- **Инфляция** (годовая инфляция по месяцам, столбец «Всего»)
""")

# ------------------- Функции загрузки с кэшированием -------------------
@st.cache_data(show_spinner=False)
def load_salary_data(uploaded_file):
    """Читает Excel с зарплатами и возвращает DataFrame ['Отрасль','Год','Зарплата']."""
    df = pd.read_excel(uploaded_file, header=None)
    # Поиск строки-заголовка, содержащей год (четыре цифры)
    header_row = 0
    for i, row in df.iterrows():
        if any(str(v).strip().startswith(('2', '1')) and len(str(v).strip()) >= 4 for v in row if pd.notna(v)):
            header_row = i
            break
    df.columns = df.iloc[header_row]
    df = df.iloc[header_row + 1:].reset_index(drop=True)
    df.rename(columns={df.columns[0]: 'Отрасль'}, inplace=True)

    # Очистка: убираем пустые строки и сноски
    df = df[df['Отрасль'].notna() & (df['Отрасль'].str.strip() != '')]
    df = df[~df['Отрасль'].str.contains(r'1\)|2\)|3\)', na=False)]
    df['Отрасль'] = df['Отрасль'].astype(str).str.strip().str.replace(r'\s+', ' ', regex=True)

    # Извлечение номеров годов из заголовков
    year_cols = [col for col in df.columns if col != 'Отрасль']
    year_mapping = {}
    for col in year_cols:
        match = re.match(r'(\d{4})', str(col))
        if match:
            year_mapping[col] = int(match.group(1))
    valid_cols = {col: year for col, year in year_mapping.items()}
    df = df[['Отрасль'] + list(valid_cols.keys())]

    # Приведение к длинному формату
    df_long = df.melt(id_vars=['Отрасль'], var_name='Год', value_name='Зарплата')
    df_long['Год'] = df_long['Год'].map(valid_cols)
    df_long['Зарплата'] = pd.to_numeric(df_long['Зарплата'], errors='coerce')
    return df_long.dropna(subset=['Зарплата'])

@st.cache_data(show_spinner=False)
def load_inflation_data(uploaded_file):
    """Читает Excel с инфляцией и возвращает DataFrame ['Год','Инфляция']."""
    df = pd.read_excel(uploaded_file)
    total_col = next((col for col in df.columns if 'всего' in str(col).lower()), None)
    if total_col is None:
        st.error("Не найден столбец с годовой инфляцией (ожидается «Всего»).")
        st.stop()
    if 'Год' not in df.columns:
        st.error("Не найден столбец «Год» в файле инфляции.")
        st.stop()
    result = df[['Год', total_col]].copy()
    result.columns = ['Год', 'Инфляция']
    result['Год'] = pd.to_numeric(result['Год'], errors='coerce')
    result['Инфляция'] = pd.to_numeric(result['Инфляция'], errors='coerce')
    return result.dropna()

def calculate_real_salary(nominal, inflation_rate):
    """Номинальная в реальную с учётом годовой инфляции (%)."""
    return nominal / (1 + inflation_rate / 100)

# ------------------- Загрузка файлов -------------------
col1, col2 = st.columns(2)
with col1:
    salary_file = st.file_uploader("📁 Файл с зарплатами (.xlsx)", type=["xlsx"])
with col2:
    inflation_file = st.file_uploader("📁 Файл с инфляцией (.xlsx)", type=["xlsx"])

if salary_file and inflation_file:
    with st.spinner('Обрабатываем данные...'):
        salary_df = load_salary_data(salary_file)
        inflation_df = load_inflation_data(inflation_file)

    merged = salary_df.merge(inflation_df, on='Год', how='left')
    if merged.empty:
        st.error("Не удалось объединить данные. Проверьте совпадение годов.")
        st.stop()

    # ------------------- Боковая панель: настройки -------------------
    st.sidebar.header("⚙️ Настройки анализа")
    available_years = sorted(merged['Год'].unique())
    base_year = st.sidebar.selectbox(
        "Базовый год для реальных зарплат",
        options=available_years,
        index=0,
        help="Все реальные зарплаты будут пересчитаны в цены этого года"
    )

    # Выбор отраслей
    all_sectors = sorted(merged['Отрасль'].unique())
    default = [s for s in all_sectors if 'всего' in s.lower()]
    if not default:
        default = all_sectors[:3]
    selected_sectors = st.sidebar.multiselect(
        "Выберите отрасли для анализа",
        options=all_sectors,
        default=default,
        help="Можно выбрать несколько отраслей, чтобы не загромождать графики"
    )

    if not selected_sectors:
        st.warning("Выберите хотя бы одну отрасль в боковой панели")
        st.stop()

    # Фильтруем данные только по выбранным отраслям
    filtered = merged[merged['Отрасль'].isin(selected_sectors)].copy()

    # Расчёт реальной зарплаты в ценах базового года
    base_inflation = inflation_df.set_index('Год')['Инфляция'].to_dict()
    def real_salary_row(row):
        nom = row['Зарплата']
        inf = row['Инфляция']
        if pd.isna(inf):
            return None
        return nom * (1 + base_inflation[base_year] / 100) / (1 + inf / 100)
    filtered['Реальная зарплата'] = filtered.apply(real_salary_row, axis=1)
    filtered = filtered.dropna(subset=['Реальная зарплата'])

    st.success("✅ Данные загружены и обработаны!")

    # ------------------- Основные метрики -------------------
    last_year = filtered['Год'].max()
    last_data = filtered[filtered['Год'] == last_year]
    avg_nominal = last_data['Зарплата'].mean()
    avg_real = last_data['Реальная зарплата'].mean()
    inf_last = inflation_df[inflation_df['Год'] == last_year]['Инфляция'].values[0] if not inflation_df[inflation_df['Год'] == last_year].empty else 0

    col1, col2, col3 = st.columns(3)
    col1.metric(f"Средняя номинальная з/п ({last_year})",
                f"{avg_nominal:,.0f} ₽")
    col2.metric(f"Средняя реальная з/п (в ценах {base_year})",
                f"{avg_real:,.0f} ₽")
    col3.metric(f"Годовая инфляция ({last_year})",
                f"{inf_last:.1f}%")

    # ------------------- График инфляции -------------------
    st.subheader("📉 Годовая инфляция")
    fig_inf = px.line(inflation_df, x='Год', y='Инфляция',
                      title='Инфляция (декабрь к декабрю предыдущего года)',
                      markers=True, labels={'Инфляция': '%'})
    st.plotly_chart(fig_inf, use_container_width=True)

    # ------------------- Динамика номинальной зарплаты -------------------
    st.subheader("📈 Динамика номинальных зарплат")
    fig_nom = px.line(filtered, x='Год', y='Зарплата', color='Отрасль',
                      title='Номинальная зарплата по выбранным отраслям',
                      markers=True, labels={'Зарплата': 'Рублей'})
    st.plotly_chart(fig_nom, use_container_width=True)

    # ------------------- Динамика реальной зарплаты -------------------
    st.subheader(f"💰 Динамика реальных зарплат (в ценах {base_year})")
    fig_real = px.line(filtered, x='Год', y='Реальная зарплата', color='Отрасль',
                       title='Реальная зарплата (с учётом инфляции)',
                       markers=True, labels={'Реальная зарплата': 'Рублей'})
    st.plotly_chart(fig_real, use_container_width=True)

    # ------------------- Сравнение отраслей за выбранный год (bar) -------------------
    st.subheader("🏭 Сравнение зарплат по отраслям за отдельный год")
    year_for_bar = st.selectbox("Год для столбчатой диаграммы",
                                available_years, index=len(available_years)-1)
    bar_data = filtered[filtered['Год'] == year_for_bar].sort_values('Зарплата', ascending=True)
    if not bar_data.empty:
        fig_bar = px.bar(bar_data, y='Отрасль', x='Зарплата',
                         title=f'Номинальные зарплаты за {year_for_bar} г.',
                         color='Зарплата', color_continuous_scale='viridis',
                         orientation='h')
        fig_bar.update_layout(yaxis={'categoryorder':'total ascending'})
        st.plotly_chart(fig_bar, use_container_width=True)
    else:
        st.info("Нет данных для выбранного года.")

    # ------------------- Темпы роста номинальной зарплаты -------------------
    st.subheader("📊 Темпы роста номинальной зарплаты (год к году)")
    growth = filtered.pivot_table(index='Отрасль', columns='Год', values='Зарплата')
    growth_pct = growth.pct_change(axis=1) * 100
    growth_long = growth_pct.reset_index().melt(id_vars='Отрасль', var_name='Год', value_name='Рост, %')
    growth_long = growth_long.dropna()
    fig_growth = px.line(growth_long, x='Год', y='Рост, %', color='Отрасль',
                         title='Годовой прирост номинальной зарплаты',
                         markers=True)
    fig_growth.add_hline(y=0, line_dash='dot', line_color='gray')
    st.plotly_chart(fig_growth, use_container_width=True)

    # ------------------- Комбинированный график: инфляция vs рост зарплат -------------------
    st.subheader("📉 Инфляция vs рост зарплат (средний по выбранным отраслям)")
    avg_growth = growth_long.groupby('Год')['Рост, %'].mean().reset_index()
    inf_years = inflation_df[inflation_df['Год'].isin(avg_growth['Год'])]
    fig_combo = make_subplots(specs=[[{"secondary_y": True}]])
    fig_combo.add_trace(
        go.Bar(x=inf_years['Год'], y=inf_years['Инфляция'], name='Инфляция',
               marker_color='lightcoral', opacity=0.7),
        secondary_y=False
    )
    fig_combo.add_trace(
        go.Scatter(x=avg_growth['Год'], y=avg_growth['Рост, %'], name='Средний рост зарплат',
                   line=dict(color='royalblue', width=3)),
        secondary_y=True
    )
    fig_combo.update_layout(title='Сравнение инфляции и среднего роста номинальных зарплат')
    fig_combo.update_yaxes(title_text="Инфляция, %", secondary_y=False)
    fig_combo.update_yaxes(title_text="Рост зарплат, %", secondary_y=True)
    st.plotly_chart(fig_combo, use_container_width=True)

    # ------------------- Доля реальной зарплаты от номинальной -------------------
    st.subheader("🧾 Реальная зарплата как % от номинальной (последний год)")
    last_year_data = filtered[filtered['Год'] == last_year].copy()
    last_year_data['Доля реальной'] = (last_year_data['Реальная зарплата'] / last_year_data['Зарплата'] * 100)
    last_year_data = last_year_data.sort_values('Доля реальной', ascending=True)
    fig_share = px.bar(last_year_data, y='Отрасль', x='Доля реальной',
                       title=f'Сколько реальных рублей остаётся от номинала ({last_year} г., цены {base_year})',
                       text=last_year_data['Доля реальной'].apply(lambda x: f'{x:.1f}%'),
                       orientation='h')
    fig_share.update_traces(textposition='outside')
    fig_share.update_layout(xaxis_title='% от номинальной зарплаты')
    st.plotly_chart(fig_share, use_container_width=True)

    # ------------------- Тепловая карта зарплат -------------------
    st.subheader("🌡️ Тепловая карта номинальных зарплат")
    heat_data = filtered.pivot_table(index='Отрасль', columns='Год', values='Зарплата')
    fig_heat = px.imshow(heat_data, text_auto='.0f', aspect='auto',
                         color_continuous_scale='Blues',
                         labels=dict(x="Год", y="Отрасль", color="Зарплата, ₽"))
    fig_heat.update_layout(title="Матрица зарплат по отраслям и годам")
    st.plotly_chart(fig_heat, use_container_width=True)

    # ------------------- Скачивание результатов -------------------
    st.subheader("💾 Скачать обработанные данные")
    output = BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        filtered.to_excel(writer, index=False, sheet_name='Данные')
        # Добавим лист с темпами роста
        growth_pct_for_dl = growth_pct.reset_index().melt(id_vars='Отрасль', var_name='Год', value_name='Рост_%')
        growth_pct_for_dl.to_excel(writer, index=False, sheet_name='Темпы роста')
    st.download_button(
        label="📥 Скачать Excel с анализом",
        data=output.getvalue(),
        file_name="salary_inflation_analysis.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )

else:
    st.info("👆 Загрузите оба файла, чтобы начать анализ.")