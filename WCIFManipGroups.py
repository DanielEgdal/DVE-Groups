from copy import deepcopy
from competitors import Competitor, competitorBasicInfo
from schedule import Schedule, scheduleBasicInfo,createDictRound,createDictGroup,getSubSeqGroupCount
from collections import defaultdict
import io
import json
from datetime import timedelta
import requests
import pytz
from pandas import Timestamp
from scorecards import genScorecards, CSVForScorecards,CSVForTimeLimits

def get_me(header):
    return requests.get("https://www.worldcubeassociation.org/api/v0/me",headers=header)
    
def get_coming_comps(header,userid):
    fromDate = (Timestamp.now() - timedelta(days=5))._date_repr
    comps_json = json.loads(requests.get(f"https://www.worldcubeassociation.org/api/v0/competitions?managed_by_me=true&start={fromDate}",headers=header).content)
    comps=  [(comp['name'],comp['id'],True,comp['end_date']) for comp in comps_json]
    regged_comps_json = json.loads(requests.get(f"https://www.worldcubeassociation.org/api/v0/users/{userid}?upcoming_competitions=true&ongoing_competitions=true",headers=header).content)
    upcoming = regged_comps_json['upcoming_competitions']
    ongoing = regged_comps_json['ongoing_competitions']
    
    comps = comps + [(comp['name'],comp['id'],False,comp['end_date']) for comp in upcoming if (comp['name'],comp['id'],True,comp['end_date']) not in comps]
    comps = comps + [(comp['name'],comp['id'],False,comp['end_date']) for comp in ongoing if (comp['name'],comp['id'],True,comp['end_date']) not in comps]
    comps.sort(key=lambda x:x[3])
    return comps

def getWcif(id,header):
    wcif = requests.get(f"https://api.worldcubeassociation.org/competitions/{id}/wcif/version/2.2",headers=header)
    return json.loads(wcif.content),wcif.status_code

def getWCIFPublic(id):
    wcif = requests.get(f"https://api.worldcubeassociation.org/competitions/{id}/wcif/version/2.2")
    return json.loads(wcif.content),wcif.status_code

def postWcif(id,wcif,header,text_log):
    r = requests.patch(f"https://api.worldcubeassociation.org/competitions/{id}/wcif", json=wcif,headers=header)
    text_log.write(f"Status code of post wcif: {r}. {r.content} \n")

def doEntireWCIFPost(compid,data,people,schedule,header,text_log):
    updateScrambleCount(data,schedule)
    cleanChildActivityWCIF(data)
    cleanAssignmentsWCIF(data)
    createChildActivityWCIF(data,schedule)
    enterPersonActivitiesWCIF(data,people,schedule)
    mirrorDualRoundWCIF(data,schedule)
    postWcif(compid,data,header,text_log)

def mirrorDualRoundWCIF(data,scheduleInfo):
    if not scheduleInfo.dualEvents:
        return

    def allActivities(activities):
        for activity in activities:
            yield activity
            yield from allActivities(activity['childActivities'])

    activities = [
        activity for venue in data['schedule']['venues']
        for room in venue['rooms'] for activity in room['activities']
    ]
    next_id = max(activity['id'] for activity in allActivities(activities)) + 1
    for event in sorted(scheduleInfo.dualEvents):
        first = [activity for activity in activities if activity['activityCode'] == f'{event}-r1']
        second = [activity for activity in activities if activity['activityCode'] == f'{event}-r2']
        if len(first) != 1 or len(second) != 1:
            raise ValueError(f"Dual rounds require exactly one scheduled activity per round: {event}")
        first, second = first[0], second[0]
        group_times = scheduleInfo.subSeqGroupTimes[event+'2']
        if not first['childActivities'] or len(first['childActivities']) != len(group_times):
            raise ValueError(f"Dual-round group counts do not match for {event}")
        old_ids = {activity['id'] for activity in allActivities([second])}
        second['childActivities'] = []
        second['extensions'] = deepcopy(first['extensions'])
        activity_ids = {}
        for child in first['childActivities']:
            if child['childActivities']:
                raise NotImplementedError(f"Nested dual-round groups are not supported: {event}")
            group = int(child['activityCode'].rsplit('-g',1)[1])
            clone = deepcopy(child)
            clone['id'] = next_id
            next_id += 1
            clone['activityCode'] = f'{event}-r2-g{group}'
            clone['name'] = f"{second['name']}, Round 2 Group {group}"
            start, end = group_times[group]
            clone['startTime'] = start.tz_convert(pytz.utc).isoformat().replace('+00:00','Z')
            clone['endTime'] = end.tz_convert(pytz.utc).isoformat().replace('+00:00','Z')
            second['childActivities'].append(clone)
            activity_ids[child['id']] = clone['id']
        for person in data['persons']:
            person['assignments'] = [assignment for assignment in person['assignments'] if assignment['activityId'] not in old_ids]
            person['assignments'].extend(
                dict(assignment,activityId=activity_ids[assignment['activityId']])
                for assignment in list(person['assignments']) if assignment['activityId'] in activity_ids
            )

def updateScrambleCount(data,scheduleInfo): 
    for idx,event in enumerate(data['events']): 
        if event['id'] in ['333fm','333mbf']:
            continue
        if event['id'] in scheduleInfo.combinedEvents:
            scrambleSetCount = len(scheduleInfo.groups["-".join(scheduleInfo.combinedEvents)])
        else:
            scrambleSetCount = len(scheduleInfo.groups[event['id']])
        data['events'][idx]['rounds'][0]['scrambleSetCount'] = scrambleSetCount
        for rid,round in enumerate(event['rounds']): # Subsequent rounds
            roundNumber = round['id'].split('-')[1][1:]
            if roundNumber != '1':
                scrambleSetCount = scheduleInfo.subSeqGroupCount[event['id']+roundNumber]
                data['events'][idx]['rounds'][rid]['scrambleSetCount'] = scrambleSetCount

def cleanChildActivityWCIF(data):
    for vid, venue in enumerate(data['schedule']['venues']):
        for rid,room in enumerate(venue['rooms']):
            for aid,activity in enumerate(room['activities']):
                eventSplit = activity['activityCode'].split('-')
                data['schedule']['venues'][vid]['rooms'][rid]['activities'][aid]['childActivities'] = []
                data['schedule']['venues'][vid]['rooms'][rid]['activities'][aid]['extensions'] = []

def cleanAssignmentsWCIF(data):
    for pid,person in enumerate(data['persons']):
        if type(person['registration']) == dict:
            if person['registration']['status'] == 'accepted':
                data['persons'][pid]['assignments'] = []

def createChildActivityWCIF(data,scheduleInfo):
    childIdCounter= max([int(activity['id']) for vid, venue in enumerate(data['schedule']['venues'])
        for rid,room in enumerate(venue['rooms'])
            for aid,activity in enumerate(room['activities'])])+1
    extensionTemplate = {'id': 'dve.CompetitionConfig', 
    'specUrl': 'https://tools.danskspeedcubingforening.com/wcif-extensions/CompetitionConfig.json', 
    'data': {'capacity': 1, 'groups': 1, 'scramblers': 2, 'runners': 2, 'assignJudges': True}}
    childTemplate = {'id': 0, 'name': 'Event Name, Round 0, Group 0', 
    'activityCode': 'wcaeventid-r0-g0', 'startTime': 'yyyy-mm-ddThh:mm:ssZ', 'endTime': 'yyyy-mm-ddThh:mm:ssZ', 
    'childActivities': [], 'extensions': []}
    for vid, venue in enumerate(data['schedule']['venues']):
        for rid,room in enumerate(venue['rooms']):
            for aid,activity in enumerate(room['activities']):
                # if activity['id'] == 54: # TODO multiple schedule times of one event gives crash.
                #     continue
                eventSplit = activity['activityCode'].split('-')
                if ((eventSplit[1][-1] == '1' and len(eventSplit) == 2) and eventSplit[0] in scheduleInfo.groupTimes) or len(eventSplit) > 2 or (eventSplit[0] in scheduleInfo.combinedEvents and eventSplit[1][-1] == '1'):
                    if eventSplit[0] == '333mbf':
                        eventSplit[0] = f'333mbf{eventSplit[2][-1]}'
                    if eventSplit[0] == '333fm':
                        continue
                    if eventSplit[0] in scheduleInfo.combinedEvents:
                        eventt = "-".join(scheduleInfo.combinedEvents)
                    else:
                        eventt = eventSplit[0]
                    scheduleInfo.childActivityMapping[eventSplit[0]] = {}
                    data['schedule']['venues'][vid]['rooms'][rid]['activities'][aid]['extensions'].append(deepcopy(extensionTemplate))
                    data['schedule']['venues'][vid]['rooms'][rid]['activities'][aid]['extensions'][0]['data']['groups'] = len(scheduleInfo.groupTimes[eventt])
                    data['schedule']['venues'][vid]['rooms'][rid]['activities'][aid]['extensions'][0]['data']['scramblers'] = len(scheduleInfo.groupScramblers[eventt][1])
                    data['schedule']['venues'][vid]['rooms'][rid]['activities'][aid]['extensions'][0]['data']['runners'] = len(scheduleInfo.groupRunners[eventt][1])
                    for gid,groupNum in enumerate(scheduleInfo.groupTimes[eventt]):
                        data['schedule']['venues'][vid]['rooms'][rid]['activities'][aid]['childActivities'].append(deepcopy(childTemplate))
                        data['schedule']['venues'][vid]['rooms'][rid]['activities'][aid]['childActivities'][gid]['id'] = childIdCounter
                        scheduleInfo.childActivityMapping[eventSplit[0]][groupNum] =childIdCounter
                        childIdCounter += 1
                        data['schedule']['venues'][vid]['rooms'][rid]['activities'][aid]['childActivities'][gid]['name'] = f"{data['schedule']['venues'][vid]['rooms'][rid]['activities'][aid]['name']}, Round 1 Group {groupNum}"
                        if eventt[:6] == '333mbf':
                            activityCodeSplit = f"{data['schedule']['venues'][vid]['rooms'][rid]['activities'][aid]['activityCode']}".split('-')
                            activityCode = "-".join(activityCodeSplit[:-1])
                            attempt = activityCodeSplit[-1]
                            activityCode = f"{activityCode}-g{groupNum}-{attempt}"
                        else:
                            activityCode = f"{data['schedule']['venues'][vid]['rooms'][rid]['activities'][aid]['activityCode']}-g{groupNum}"
                        data['schedule']['venues'][vid]['rooms'][rid]['activities'][aid]['childActivities'][gid]['activityCode'] = activityCode
                        startTime = str(scheduleInfo.groupTimes[eventt][groupNum][0].tz_convert(pytz.utc).to_datetime64()).split('.')[0]+'Z'
                        endTime = str(scheduleInfo.groupTimes[eventt][groupNum][1].tz_convert(pytz.utc).to_datetime64()).split('.')[0]+'Z'
                        data['schedule']['venues'][vid]['rooms'][rid]['activities'][aid]['childActivities'][gid]['startTime'] = startTime
                        data['schedule']['venues'][vid]['rooms'][rid]['activities'][aid]['childActivities'][gid]['endTime'] = endTime
                else:
                    pass
        data['schedule']['venues'][vid]['rooms'][rid]['extensions'] = [{"id":"groupifier.RoomConfig","specUrl":"https://groupifier.jonatanklosko.com/wcif-extensions/RoomConfig.json","data":{"stations":scheduleInfo.amountStations}}]
    data['extensions'] = [{"id":"dve.CompetitionConfig",
    "specUrl":"https://tools.danskspeedcubingforening.com/wcif-extensions/CompetitionConfig.json",
    "data":{'stations':scheduleInfo.amountStations}}]

def enterPersonActivitiesWCIF(data,personInfo,scheduleInfo):
    assignmentTemplate = {"activityId":66,"stationNumber":None,"assignmentCode":"competitor"}
    for pid,person in enumerate(data['persons']):
        depth = 0
        if type(person['registration']) == dict:
            if person['registration']['status'] == 'accepted':
                for event in personInfo[person['name']].groups:
                    data['persons'][pid]['assignments'].append(deepcopy(assignmentTemplate))
                    data['persons'][pid]['assignments'][depth]['activityId'] = scheduleInfo.childActivityMapping[event][personInfo[person['name']].groups[event]]
                    data['persons'][pid]['assignments'][depth]['stationNumber'] = personInfo[person['name']].stationNumbers[event]
                    depth+=1

                for event in personInfo[person['name']].assignments:
                    for assignment in personInfo[person['name']].assignments[event]:
                        data['persons'][pid]['assignments'].append(deepcopy(assignmentTemplate))
                        if type(assignment) == int:
                            data['persons'][pid]['assignments'][depth]['activityId'] = scheduleInfo.childActivityMapping[event][assignment]
                            data['persons'][pid]['assignments'][depth]['assignmentCode'] = "staff-judge"
                        else:
                            assignment = assignment[1:]
                            if assignment[0] == 'S':
                                assignment = int(assignment[1:])
                                data['persons'][pid]['assignments'][depth]['activityId'] = scheduleInfo.childActivityMapping[event][assignment]
                                data['persons'][pid]['assignments'][depth]['assignmentCode'] = "staff-scrambler"
                            else: # should be runner
                                assignment = int(assignment[1:])
                                data['persons'][pid]['assignments'][depth]['activityId'] = scheduleInfo.childActivityMapping[event][assignment]
                                data['persons'][pid]['assignments'][depth]['assignmentCode'] = "staff-runner"
                        depth+=1

def readExistingAssignments(wcif,authorized):
    people, _,_ = competitorBasicInfo(wcif,authorized=authorized)
    schedule = scheduleBasicInfo(wcif,people,[],[],len(people),1,False,io.StringIO())

    ids_to_group = {}
    group_to_id = {}
    seen_events = set()
    dual_assignment_ids = set()
    for venue in wcif['schedule']['venues']:
        for room in venue['rooms']:
            for activity in room['activities']:
                activity_split = activity['activityCode'].split('-')
                if activity['activityCode'] == f'{activity_split[0]}-r2' and activity_split[0] in schedule.dualEvents:
                    dual_assignment_ids.update(child['id'] for child in activity['childActivities'])
                # print(activity_split[1][1:])
                if len(activity_split) >= 2 and activity_split[1][1:] == '1':
                    event = activity_split[0]
                    if event == '333mbf':
                        event = '333mbf1'
                    if activity['childActivities'] and event not in seen_events:
                        createDictRound(schedule,event)
                        seen_events.add(event)
                    for child in activity['childActivities']:
                        activity_id = child['id']
                        group_activity_split = child['activityCode'].split('-')
                        group = int(group_activity_split[-1][1:])
                        ids_to_group[activity_id] = (event,group)
                        group_to_id[(event,group)] = activity_id
                        if event not in schedule.groups:
                            createDictRound(schedule,event)
                        if group not in schedule.groups[event]:
                            createDictGroup(schedule,event,group)
    schedule.getIndividualGroupTimes()
    getSubSeqGroupCount(1,schedule,io.StringIO())
    schedule.getSubSeqGroupTimes()
    max_station = 0
    # person_activities = {}
    # person_to_id = {}
    station_fixes = []
    requires_patch = False

    for person in wcif['persons']:
        if person['registrantId']:
            # person_activities[person['name']] = {}
            # person_to_id[person['name']] = person['registrantId']
            for activity in person['assignments']:
                if activity['activityId'] in dual_assignment_ids:
                    continue
                try:
                    event, group = ids_to_group[activity['activityId']]
                    if event == '333mbf':
                        event = '333mbf1'
                    stationnumber = activity['stationNumber']
                except: # This is due to people being assigned to an event instead of a group, i.e. assignments done with a bad program and not compatible here.
                    if activity['activityId'] < 200:
                        print('fail',person['name'],activity['activityId'])
                    continue
                if activity['assignmentCode'] == 'competitor':
                    # person_activities[person['name']][event] = (group,stationnumber)
                    people[person['name']].groups[event] = group
                    people[person['name']].stationNumbers[event] = stationnumber
                    schedule.groups[event][group].append(person['name'])
                    if not stationnumber:
                        stationnumber = 0
                        station_fixes.append((person['name'],event,group))
                        requires_patch = True
                    schedule.stationOveriew[event][group][person['name']] = stationnumber
                    max_station = max(max_station,stationnumber)
                elif activity['assignmentCode'] == "staff-scrambler":
                    people[person['name']].assignments[event].append(f";S{group}")
                    schedule.groupScramblers[event][group].append(person['name'])
                elif activity['assignmentCode'] == "staff-judge":
                    people[person['name']].assignments[event].append(f"{group}")
                    schedule.groupJudges[event][group].append(person['name'])
                elif activity['assignmentCode'] == "staff-runner":
                    people[person['name']].assignments[event].append(f";R{group}")
                    schedule.groupRunners[event][group].append(person['name'])
    if requires_patch:
        # TODO take an argument whether or not to patch
        to_patch = defaultdict(dict)
        for person, event, group in station_fixes:
            stations_for_group = [val for val in schedule.stationOveriew[event][group].values()]
            if min(stations_for_group)>1:
                new_station = min(stations_for_group)-1
            else:
                new_station = max(stations_for_group)+1
            schedule.stationOveriew[event][group][person] = new_station
            people[person].stationNumbers[event] = new_station
            to_patch[person][group_to_id[(event,group)]] = new_station
            # print(person, event, group,new_station)
        # enterPersonActivitiesWCIF()
        for pid,person in enumerate(wcif['persons']):
            if person['name'] not in to_patch:
                continue
            for aid, assignment in enumerate(wcif['persons'][pid]['assignments']):
                if assignment['activityId'] in to_patch[person['name']]:
                    print('did wcif update')
                    wcif['persons'][pid]['assignments'][aid]['stationNumber'] = to_patch[person['name']][assignment['activityId']]
                    # print(person['name'],assignment['activityId'],to_patch[person['name']][assignment['activityId']])
        mirrorDualRoundWCIF(wcif,schedule)
    
    return people, schedule, max_station, requires_patch
