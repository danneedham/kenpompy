"""
This module contains functions for scraping the team page kenpom.com tables into
pandas dataframes
"""

import pandas as pd
import numpy as np
from io import StringIO
import json

from setuptools.config.pyprojecttoml import validate

from .misc import get_current_season
import re
from cloudscraper import CloudScraper
from bs4 import BeautifulSoup
from codecs import encode, decode
from typing import Optional
from .utils import get_html, validate_season

DEPTH_CHART_POSITIONS = ['PG', 'SG', 'SF', 'PF', 'C']
DEPTH_CHART_PCT_KEYS = ['PctPG', 'PctSG', 'PctSF', 'PctPF', 'PctC']
# Matches kenpom.com team page buildDepthChart() threshold.
DEPTH_CHART_MIN_PCT = 4.50

def get_valid_teams(browser: CloudScraper, season: Optional[str]=None):
	"""
	Scrapes the teams (https://kenpom.com) into a list.

	Args:
		browser (CloudScraper): Authenticated browser with full access to kenpom.com generated
			by the `login` function
		season (str, optional): Used to define different seasons. 1999 is the earliest available season.

	Returns:
		team_list (list): List containing all valid teams for the given season on kenpom.com.
	"""

	url = "https://kenpom.com"
	url = url + '?y=' + str(season)

	teams = BeautifulSoup(get_html(browser, url), "html.parser")
	table = teams.find_all('table')[0]
	team_df = pd.read_html(StringIO(str(table)))
	# Get only the team column.
	team_df = team_df[0].iloc[:, 1]
	# Remove NCAA tourny seeds for previous seasons.
	team_df = team_df.str.replace(r'\d+\**', '', regex=True)
	team_df = team_df.str.rstrip()
	team_df = team_df.dropna()
	# Remove leftover team headers
	team_list = team_df.values.tolist()
	team_list = [team for team in team_df if team != "Team"]

	return team_list

def get_schedule(browser: CloudScraper, team: Optional[str]=None, season: Optional[str]=None):
	"""
	Scrapes a team's schedule from (https://kenpom.com/team.php) into a dataframe.

	Args:
		browser (CloudScraper): Authenticated browser with full access to kenpom.com generated
			by the `login` function
		team (str, optional): Used to determine which team to scrape for schedule.
		season (str, optional): Used to define different seasons. 1999 is the earliest available season.

	Returns:
		team_df (pandas dataframe): Dataframe containing a team's schedule for the given season.

	Raises:
		ValueError if `season` is less than 1999.
		ValueError if `season` is greater than the current year.
		ValueError if `team` is not in the valid team list.
	"""

	url = 'https://kenpom.com/team.php'
	current_season = get_current_season(browser)

	if season:
		if int(season) < 1999:
			raise ValueError(
				'season cannot be less than 1999, as data only goes back that far.')
		if int(season) > int(current_season):
			raise ValueError(
				'season cannot be greater than the current year.')
	else:
		season = current_season

	if team==None or team not in get_valid_teams(browser, season):
			raise ValueError(
				'the team does not exist in kenpom in the given year.  Check that the spelling matches (https://kenpom.com) exactly.')
	
	# Sanitize team name
	team = team.replace(" ", "+")
	team = team.replace("&", "%26")
	url = url + "?team=" + str(team)
	url = url + "&y=" + str(season)

	schedule = BeautifulSoup(get_html(browser, url), "html.parser")
	table = schedule.find_all('table')[1]
	schedule_df = pd.read_html(StringIO(str(table)))

	# Dataframe Tidying
	schedule_df = schedule_df[0]
	# Teams 2010 and earlier do not show their team rank, add column for consistency
	if(len(schedule_df.columns) == 10):
		schedule_df.insert(1, 'Team Rank', '')
	schedule_df.columns = ['Date', 'Team Rank', 'Opponent Rank', 'Opponent Name', 'Result', 'Possession Number',
					  'A', 'Location', 'Record', 'Conference', 'B']
	schedule_df = schedule_df.drop(columns = ['A', 'B'])
	schedule_df = schedule_df.fillna('')

	# Add postseason tournament info to a distinct column
	schedule_df['Postseason'] = None
	# Enumerate tournament names and their row indices
	postseason_labels = schedule_df[(schedule_df['Team Rank'].str.contains('Tournament')) | (schedule_df['Team Rank'].str.contains('Postseason'))].reset_index()[['index', 'Date']].values.tolist()
	# Tournament name preprocessing
	postseason_labels = list(map(lambda x: [x[0], re.sub(r'(?:\sConference)?\sTournament.*?$', '', x[1])], postseason_labels))
	# Loop tournaments in schedule and apply to associated games
	i = 0
	while i < len(postseason_labels):
		if i != len(postseason_labels) - 1:
			schedule_df.loc[postseason_labels[i][0]:postseason_labels[i+1][0]-1, 'Postseason'] = postseason_labels[i][1]
		else:
			schedule_df.loc[postseason_labels[i][0]:, 'Postseason'] = postseason_labels[i][1]
		i += 1
	# Remove table data not corresponding to a scheduled competition
	schedule_df = schedule_df[schedule_df['Date'] != schedule_df['Result']]
	schedule_df = schedule_df[schedule_df['Date'] != 'Date']

	return schedule_df.reset_index(drop=True)

def get_scouting_report(browser: CloudScraper, team: str, season: Optional[int]=None, conference_only: bool=False):
	"""
    Retrieves and parses team scouting report data from (https://kenpom.com/team.php) into a dictionary.

    Args:
    	browser (CloudScraper): The mechanize browser object for web scraping.
    	team (str): team: Used to determine which team to scrape for schedule.
    	season (int, optional): Used to define different seasons. 1999 is the earliest available season.
    	conference_only (bool, optional): When True, only conference-related stats are retrieved; otherwise, all stats are fetched.

    Returns:
    	dict: A dictionary containing various team statistics.

    Raises:
    	ValueError if the provided season is earlier than 1999 or greater than the current year
		ValueError if the team name is invalid or not found in the specified year
	"""

	url = 'https://kenpom.com/team.php'

	current_season = get_current_season(browser)

	if season:
		if int(season) < 1999:
			raise ValueError(
				'season cannot be less than 1999, as data only goes back that far.')
		if int(season) > current_season:
			raise ValueError(
				'season cannot be greater than the current year.')
	else:
		season = int(current_season)

	if team==None or team not in get_valid_teams(browser, season):
			raise ValueError(
				'the team does not exist in kenpom in the given year.  Check that the spelling matches (https://kenpom.com) exactly.')
	
	# Sanitize team name
	team = team.replace(" ", "+")
	team = team.replace("&", "%26")
	url = url + "?team=" + str(team)
	url = url + "&y=" + str(season)

	report = BeautifulSoup(get_html(browser, url), "html.parser")
	scouting_report_scripts = report.find("script", { "type": "text/javascript", "src": ""} )

	extraction_pattern = re.compile(r"\$\(\"td#(?P<token>[A-Za-z0-9]+)\"\)\.html\(\"(.+)\"\);")
	if conference_only:
		pattern = re.compile(r"\$\(':checkbox'\).click\(function\(\) \{([^\}]+)}")
	else:
		pattern = re.compile(r"function tableStart\(\) \{([^\}]+)}")

	stats = extraction_pattern.findall(decode(encode(pattern.search(str(scouting_report_scripts.contents[0])).groups()[0], 'latin-1', 'backslashreplace'), 'unicode-escape'))
	stats = list(map(lambda x: (x[0], float(BeautifulSoup(x[1], "lxml").find('a').contents[0]), int(str(BeautifulSoup(x[1], "lxml").find('span', { "class": "seed" }).contents[0]))), stats[2:]))
	# Defaulting each stat to '' for earlier years which might not have all the stats
	stats_df = {'OE': '', 'OE.Rank': '', 'DE': '', 'DE.Rank': '', 'Tempo': '', 'Tempo.Rank': '', 'APLO': '', 'APLO.Rank': '', 'APLD': '', 'APLD.Rank': '', 'eFG': '', 'eFG.Rank': '', 'DeFG': '', 'DeFG.Rank': '', 'TOPct': '', 'TOPct.Rank': '', 'DTOPct': '', 'DTOPct.Rank': '', 'ORPct': '', 'ORPct.Rank': '', 'DORPct': '', 'DORPct.Rank': '', 'FTR': '', 'FTR.Rank': '', 'DFTR': '', 'DFTR.Rank': '', '3Pct': '', '3Pct.Rank': '', 'D3Pct': '', 'D3Pct.Rank': '', '2Pct': '', '2Pct.Rank': '', 'D2Pct': '', 'D2Pct.Rank': '', 'FTPct': '', 'FTPct.Rank': '', 'DFTPct': '', 'DFTPct.Rank': '', 'BlockPct': '', 'BlockPct.Rank': '', 'DBlockPct': '', 'DBlockPct.Rank': '', 'StlRate': '', 'StlRate.Rank': '', 'DStlRate': '', 'DStlRate.Rank': '', 'NSTRate': '', 'NSTRate.Rank': '', 'DNSTRate': '', 'DNSTRate.Rank': '', '3PARate': '', '3PARate.Rank': '', 'D3PARate': '', 'D3PARate.Rank': '', 'ARate': '', 'ARate.Rank': '', 'DARate': '', 'DARate.Rank': '', 'PD3': '', 'PD3.Rank': '', 'DPD3': '', 'DPD3.Rank': '', 'PD2': '', 'PD2.Rank': '', 'DPD2': '', 'DPD2.Rank': '', 'PD1': '', 'PD1.Rank': '', 'DPD1': '', 'DPD1.Rank': ''}	
	for stat in stats:
		stats_df[stat[0]] = stat[1]
		stats_df[stat[0]+'.Rank'] = stat[2]
	return stats_df

def get_player_stats(browser: CloudScraper, team: str, season: Optional[int]=None, conference_only: bool=False):
	url = 'https://kenpom.com/team.php'

	current_season = get_current_season(browser)
	season = validate_season(browser, current_season, season)

	if team == None or team not in get_valid_teams(browser, season):
		raise ValueError(
			'the team does not exist in kenpom in the given year.  Check that the spelling matches (https://kenpom.com) exactly.')

	# Sanitize team name
	team = team.replace(" ", "+")
	team = team.replace("&", "%26")
	url = url + "?team=" + str(team)
	url = url + "&y=" + str(season)

	players = BeautifulSoup(get_html(browser, url), "html.parser")
	table = players.find("table", id="player-table")
	player_df = pd.read_html(StringIO(str(table)))[0]
	player_df = player_df.rename(columns={'Unnamed: 0': 'Number', 'Unnamed: 1': 'Name'})

	player_categories = [
		"Go-to guys (>28% of possessions used)",
		"Major Contributors (24-28% of possessions used)",
		"Significant Contributors (20-24% of possessions used)",
		"Role Players (16-20% of possessions used)",
		"Limited roles (12-16% of possessions used)",
		"Nearly invisible (<12% of possessions used)",
		"Benchwarmers (played in fewer than 10% of team's minutes)"
	]

	player_df = player_df[~player_df["Name"].isin(player_categories)]
	player_df["Name"] = player_df["Name"].apply(clean_player_name)
	return player_df


def clean_player_name(name):
	# Remove "National Rank" from player name
	name = re.sub(r'\s*National Rank$', '', name)

	# Remove integer rank from player name
	name = re.sub(r'\s*\d+\s*$', '', name)

	return name.strip()


def parse_player_info_from_depth_chart(info):
	if info is None or (isinstance(info, float) and np.isnan(info)):
		return pd.Series({
			"Number": np.nan,
			"Name": np.nan,
			"Height": np.nan,
			"Weight": np.nan,
			"ClassYear": np.nan
		})

	tokens = str(info).split()

	number = np.nan
	height = np.nan
	weight = np.nan
	class_year = np.nan
	name_parts = []

	CLASS_YEARS = {'FR', 'SO', 'JR', 'SR'}
	HEIGHT_PATTERN = re.compile(r"^\d{1,2}-\d{1,2}$")

	if tokens and tokens[0].isdigit():
		number = int(tokens[0])
		tokens = tokens[1:]

	for token in tokens:
		upper = token.upper()
		if HEIGHT_PATTERN.match(token) and pd.isna(height):
			height = token
		elif upper in CLASS_YEARS and pd.isna(class_year):
			class_year = upper
		elif token.isdigit() and pd.isna(weight):
			weight = int(token)
		else:
			name_parts.append(token)

	name = " ".join(name_parts) if name_parts else np.nan

	return pd.Series({
		"Number": number,
		"Name": name,
		"Height": height,
		"Weight": weight,
		"ClassYear": class_year
	})


def _extract_players_json(page_text: str):
	match = re.search(r'const\s+players\s*=\s*\[', page_text)
	if not match:
		return None
	players, _ = json.JSONDecoder().raw_decode(page_text, match.end() - 1)
	return players


def _jersey_numbers_by_name(teams_page: BeautifulSoup):
	table = teams_page.find("table", id="player-table")
	if table is None:
		return {}

	player_df = pd.read_html(StringIO(str(table)))[0]
	player_df = player_df.rename(columns={'Unnamed: 0': 'Number', 'Unnamed: 1': 'Name'})
	if 'Name' not in player_df.columns or 'Number' not in player_df.columns:
		return {}

	numbers = {}
	for _, row in player_df.iterrows():
		name = row.get('Name')
		if pd.isna(name):
			continue
		clean_name = clean_player_name(str(name))
		number = row.get('Number')
		if clean_name and not pd.isna(number):
			try:
				numbers[clean_name] = int(number)
			except (TypeError, ValueError):
				continue
	return numbers


def _parse_legacy_depth_chart_table(depth_chart) -> pd.DataFrame:
	depth_chart_df = pd.read_html(StringIO(str(depth_chart)))[0]
	depth_chart_df['depth'] = depth_chart_df.index + 1
	df_long = depth_chart_df.melt(id_vars='depth', var_name='position', value_name='player_info')

	percentage_rows = df_long[df_long['position'].str.endswith('.1')].copy()
	percentage_rows['position'] = percentage_rows['position'].str.replace('.1', '', regex=False)
	percentage_rows['percentage'] = percentage_rows['player_info']

	player_rows = df_long[~df_long['position'].str.endswith('.1')].copy()

	df_long_merged = player_rows.merge(
		percentage_rows[['depth', 'position', 'percentage']],
		on=['depth', 'position'],
		how='left'
	)
	df_long_merged = df_long_merged[df_long_merged['player_info'].notna()].copy()
	return df_long_merged.join(df_long_merged['player_info'].apply(parse_player_info_from_depth_chart))


def _parse_js_depth_chart(teams_page: BeautifulSoup, page_text: str) -> pd.DataFrame:
	players = _extract_players_json(page_text)
	if not players:
		raise ValueError('KenPom depth chart players data not found on team page.')

	jersey_by_name = _jersey_numbers_by_name(teams_page)
	rows = []

	for position, pct_key in zip(DEPTH_CHART_POSITIONS, DEPTH_CHART_PCT_KEYS):
		position_players = []
		for player in players:
			pct = float(player.get(pct_key) or 0)
			if pct > DEPTH_CHART_MIN_PCT:
				position_players.append((pct, player))
		position_players.sort(key=lambda item: item[0], reverse=True)

		for depth, (pct, player) in enumerate(position_players, start=1):
			name = player.get('Name')
			height = player.get('Height')
			weight = player.get('Weight')
			year = player.get('Year')
			number = jersey_by_name.get(name, np.nan)

			info_parts = []
			if not pd.isna(number):
				info_parts.append(str(int(number)))
			if name:
				info_parts.append(str(name))
			if height:
				info_parts.append(str(height))
			if weight is not None and not (isinstance(weight, float) and np.isnan(weight)):
				info_parts.append(str(int(weight) if isinstance(weight, float) and weight == int(weight) else weight))
			if year:
				info_parts.append(str(year))

			rows.append({
				'depth': depth,
				'position': position,
				'player_info': ' '.join(info_parts),
				'percentage': f'{int(round(pct))}%',
				'Number': number,
				'Name': name,
				'Height': height,
				'Weight': weight,
				'ClassYear': str(year).upper() if year else np.nan,
			})

	return pd.DataFrame(rows)


def get_depth_chart(browser: CloudScraper, team: str, season: Optional[int]=None, conference_only: bool=False):
	url = 'https://kenpom.com/team.php'

	current_season = get_current_season(browser)
	season = validate_season(browser, current_season, season)

	if team == None or team not in get_valid_teams(browser, season):
		raise ValueError(
			'the team does not exist in kenpom in the given year.  Check that the spelling matches (https://kenpom.com) exactly.')

	# Sanitize team name
	team = team.replace(" ", "+")
	team = team.replace("&", "%26")
	url = url + "?team=" + str(team)
	url = url + "&y=" + str(season)

	page_html = get_html(browser, url)
	page_text = page_html.decode('utf-8', errors='replace') if isinstance(page_html, (bytes, bytearray)) else page_html
	teams_page = BeautifulSoup(page_text, "html.parser")

	# Older seasons still expose a static dc-table; current pages render via JS.
	depth_chart = teams_page.find("table", id="dc-table")
	if depth_chart is not None:
		return _parse_legacy_depth_chart_table(depth_chart)

	return _parse_js_depth_chart(teams_page, page_text)




